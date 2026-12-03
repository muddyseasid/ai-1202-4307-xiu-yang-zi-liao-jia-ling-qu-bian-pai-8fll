from json import loads
import os
from pathlib import Path
import subprocess
import sys

from stitchcards.reading_shelf.service import stored
from stitchcards.desk import Desk, principal
from stitchcards.domain import ROUTE, replay
from stitchcards.http_api import dispatch
from stitchcards.primitives import Problem
from tests import Workspace, make_book


class TestReceipt(Workspace):
    def test_empty_result_has_zero_coverage_and_a_named_outcome(self):
        # TRAP-43: an empty positive set has a deliberate zero-coverage state.
        self.install_catalog()
        empty=self.desk.lookup({**self.case['normal'],'query':'-不可用','request':'empty-evidence'},self.reader)
        self.assertEqual(empty['status'],'insufficient_evidence')
        self.assertEqual(empty['rows'],[])
        self.assertEqual(empty['metrics']['query_coverage'],0)

    def test_mixed_batch_matches_single_request(self):
        # TRAP-53: a neighboring query of a different length cannot bias this one.
        self.install_catalog()
        self.install_observations()
        normal=self.case['normal']
        one=self.desk.lookup(normal,self.reader)
        mixed=self.desk.lookup_many({'queries':[{**normal,'query':'unexpectedword '*12,'request':'not-in-domain'},normal]},self.reader)
        self.assertEqual(mixed['decisions'][1],one)
        self.assertEqual(mixed['decisions'][0]['rows'],[])

    def test_revision_invalidates_every_stage_and_returns_from_new_process(self):
        # TRAP-54: an index built under the old dictionary cannot leak through a publish.
        self.install_catalog()
        self.install_observations()
        first=self.desk.lookup(self.case['normal'],self.reader)
        self.desk.stage(self.case['delta'])
        self.desk.release({'expected':1,'batch':self.case['delta']['batch'],'aliases':self.case['aliases_next']})
        fresh=Desk(self.path).lookup(self.case['normal'],self.reader)
        self.assertNotEqual(first['settings_stamp'],fresh['settings_stamp'])
        self.assertEqual(fresh['versions'],dict(terms=2,index=2,policy=2,receipt=2))
        self.assertIn('复核',fresh['query']['effective'])

    def test_followup_and_retry_reauthorize_revoked_listing(self):
        self.install_catalog()
        self.install_observations()
        question=self.case['normal']
        first=self.desk.lookup(question,self.reader)
        target=first['rows'][0]['key']
        self.desk.update({'event':'access-narrowed','kind':'access','target':target,'revision':1,
                          'at':self.at,'data':{'roles':['reviewer']}})
        retry=self.desk.lookup(question,self.reader)
        follow=self.desk.lookup({**question,'request':'second-look','query':'还有呢','follows':question['request']},self.reader)
        self.assertNotIn(target,{row['key'] for row in retry['rows']})
        self.assertNotIn(target,{row['key'] for row in follow['rows']})
        self.assertTrue(follow['query']['follows_context'])
        other=principal('reader','another-reader')
        with self.assertRaisesRegex(Problem,'UNKNOWN_PREVIOUS_REQUEST'):
            self.desk.lookup({**question,'request':'private','follows':question['request']},other)

    def test_request_id_collision_does_not_overwrite_saved_context(self):
        self.install_catalog()
        self.install_observations()
        original=self.case['normal']
        self.desk.lookup(original,self.reader)
        with self.assertRaisesRegex(Problem,'REQUEST_ID_CONFLICT'):
            self.desk.lookup({**original,'query':'another-word'},self.reader)
        with self.desk.store.transaction() as connection:
            data=stored(connection,':'.join((self.reader.market,self.reader.role,self.reader.name)),original['request'])
        self.assertEqual(data['question'],original['query'])

    def test_end_to_end_replay_reconciles_every_stage(self):
        actual=replay(self.desk)
        self.assertEqual(actual['health']['storage'],'wal')
        self.assertEqual(len(actual['initial_import']['quarantine']),4)
        for name, edition in (('normal',1),('degraded',1),('updated',2),('restored',3)):
            result=actual[name]
            self.assertEqual(set(result['versions'].values()),{edition})
            portions=result['metrics']
            self.assertEqual(portions['considered'],portions['eligible']+portions['withheld'])
        self.assertEqual(actual['rollback']['suppressed'],['archived-proof'])
        self.assertEqual(actual['normal']['rows'][0]['reason'],self.case['expect']['baseline'])

    def test_http_dispatch_permissions_and_normal_result(self):
        status,health=dispatch(self.desk,'GET','/healthz')
        self.assertEqual((status,health['edition']),(200,0))
        with self.assertRaisesRegex(Problem,'OPERATOR_TOKEN_REQUIRED'):
            dispatch(self.desk,'POST','/api/import',self.case['feed'])
        self.install_catalog()
        self.install_observations()
        status,answer=dispatch(self.desk,'POST',ROUTE,self.case['normal'])
        self.assertEqual(status,200)
        self.assertEqual(answer['rows'][0]['reason'],self.case['expect']['baseline'])

    def test_cli_replay_is_structured_and_uses_separate_state(self):
        completed=subprocess.run([sys.executable,'-m','stitchcards','demo'],cwd=Path(__file__).resolve().parents[1],
                                 env={**os.environ,'PYTHONPATH':'src','PYTHONDONTWRITEBYTECODE':'1'},
                                 capture_output=True,check=True,text=True)
        demo=loads(completed.stdout)
        self.assertEqual(demo['normal']['rows'][0]['reason'],self.case['expect']['baseline'])
        self.assertEqual(demo['rollback']['edition'],3)
        self.assertEqual(self.desk.inspect()['edition'],0)

    def test_invalid_batch_is_atomic(self):
        self.install_catalog()
        self.install_observations()
        item=self.case['normal']
        with self.assertRaisesRegex(Problem,'REQUEST_ID_CONFLICT'):
            self.desk.lookup_many({'queries':[item,{**item,'query':'other-query'}]},self.reader)
        owner=':'.join((self.reader.market,self.reader.role,self.reader.name))
        with self.desk.store.transaction() as conn:
            self.assertIsNone(stored(conn,owner,item['request']))

    def test_persisted_receipts_feed_the_domain_operating_report(self):
        self.install_catalog()
        self.install_observations()
        self.desk.lookup(self.case['normal'],self.reader)
        restarted = Desk(self.path)
        summary = restarted.inspect()['traffic']
        self.assertEqual(summary['recent_receipts'],1)
        self.assertEqual(summary['by_edition'],{'1':1})
        self.assertTrue(summary['packet_shelf']['packet_placements'])

    def test_full_match_claimable_book_is_not_pushed_off_first_screen(self):
        # 首屏只列可领样册；截断时完整对上简称的可领样册优先于只对上几个字的。
        rows = [
            make_book('full-match',label='绣样图案全册',tags=['绣样','图案'],families=['outline'],freshness=0),
            make_book('partial-one',label='绣样残页一',tags=['绣样'],families=['outline'],freshness=90),
            make_book('partial-two',label='绣样残页二',tags=['绣样'],families=['outline'],freshness=80),
        ]
        self.install_books(rows)
        result = self.desk.lookup({'query':'看 绣样 图案','request':'full-match-first','at':self.at,'limit':2,
                                   'facts':{'level':1,'bundles':1,'include_kit':False,'families':['outline'],'min_left':0}},
                                  self.reader)
        keys = [row['key'] for row in result['rows']]
        self.assertEqual(keys[0],'full-match')
        self.assertEqual(len(keys),2)
        self.assertEqual(result['metrics']['eligible'],3)
        self.assertTrue(all(row['reason']=='TECHNIQUE_IN_STOCK' for row in result['rows']))

    def test_withdrawal_invalidates_old_recall_basis(self):
        # 样册停发后旧召回依据失效，首屏只反映仍有可领样册支撑的释义。
        aliases = [{'term':'针盒','target':'绣样 盘金','priority':5},
                   {'term':'针盒','target':'绣样 平针','priority':9}]
        rows = [
            make_book('book-pan',label='盘金样册',tags=['盘金','绣样'],families=['metal-thread']),
            make_book('book-ping',label='平针样册',tags=['平针','绣样'],families=['flat-stitch']),
        ]
        self.install_books(rows,aliases)
        facts = {'level':1,'bundles':1,'include_kit':False,'families':['metal-thread','flat-stitch'],'min_left':0}
        query = {'query':'看 针盒','at':self.at,'limit':5,'facts':facts}
        before = self.desk.lookup({**query,'request':'sense-basis'},self.reader)
        self.assertIn('平针',before['query']['effective'])
        self.assertEqual({row['key'] for row in before['rows']},{'book-pan','book-ping'})
        self.desk.stage({'batch':'withdraw-ping','rows':[{'key':'book-ping','revision':2,'withdraw':True}]})
        self.desk.release({'expected':1,'batch':'withdraw-ping','at':self.at+10})
        after = self.desk.lookup({**query,'request':'sense-basis-next','at':self.at+10},self.reader)
        self.assertNotIn('平针',after['query']['effective'])
        self.assertEqual({row['key'] for row in after['rows']},{'book-pan'})
        self.assertEqual(after['versions'],dict(terms=2,index=2,policy=2,receipt=2))
