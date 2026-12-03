from stitchcards.packet_editions.contracts import Edition, alias_entries
from stitchcards.needle_intent.contracts import normalize_with_offsets
from stitchcards.needle_intent.service import prepare
from stitchcards.primitives import RequestFrame, Problem
from tests import Workspace, make_book


class TestQuery(Workspace):
    def terms(self, raw, aliases, context=None, rows=None, **extra):
        frame = RequestFrame.read({'request':'query-1','query':raw,'at':self.at,**extra},self.reader)
        catalog = Edition(number=4,stamp='valid',aliases=alias_entries(aliases),rows=rows or {})
        return prepare(frame,catalog,context)

    def test_original_offsets_survive_unicode_expansion(self):
        # TRAP-45: compatibility forms and combining marks alter normalized length.
        raw = '🧵e\u0301 ＡＢ 厅'
        normalized, offsets = normalize_with_offsets(raw)
        self.assertEqual(normalized,'🧵é ab 厅')
        self.assertEqual(raw[slice(*offsets[1])],'e\u0301')
        result = self.terms(raw,[{'term':'ab','target':'archive'}])
        span = result.rewrites[0]
        self.assertEqual(raw[span.start:span.stop],'ＡＢ')
        self.assertEqual(span.replacement,'archive')

    def test_dictionary_changes_effective_terms(self):
        standard = self.terms(self.case['normal']['query'],self.case['aliases'])
        updated = self.terms(self.case['normal']['query'],self.case['aliases_next'])
        self.assertNotEqual(standard.positive,updated.positive)
        self.assertEqual(standard.edition,4)
        self.assertIn('复核',updated.positive)

    def test_negation_does_not_turn_into_positive_alias(self):
        result = self.terms('目录 -档案', [{'term':'档案','target':'政务 录像'}])
        self.assertEqual(result.positive,('目录',))
        self.assertEqual(result.excluded,('档案',))
        self.assertEqual(result.rewrites,())

    def test_alias_in_expired_window_is_ignored(self):
        result = self.terms('旧名',[{'term':'旧名','target':'新名','until':self.at}])
        self.assertEqual(result.changed,'旧名')
        self.assertEqual(result.edition,4)

    def test_followup_uses_previous_question_in_current_edition(self):
        parent = {'edition':1,'question':'找 旧名'}
        result = self.terms('还有呢',[{'term':'旧名','target':'现名'}],parent,follows='q-prev')
        self.assertTrue(result.carried)
        self.assertEqual(result.positive,('现名',))
        self.assertEqual(result.edition,4)

    def test_followup_cannot_point_to_self(self):
        with self.assertRaisesRegex(Problem,'SELF_REFERENCE'):
            self.terms('还有呢',[],{'edition':3,'question':'查 旧案'},follows='query-1')


    def test_domain_inline_qualifier_is_checked_and_removed_from_tokens(self):
        original = self.case['normal']['facts']['level']
        query = self.case['normal']['query'] + f' 级别={original}'
        routed = self.terms(query,self.case['aliases'])
        self.assertEqual(routed.facts['level'],original)
        self.assertNotIn('级别',routed.positive)
        with self.assertRaisesRegex(Problem,'CONFLICTING_INLINE'):
            self.terms(query,self.case['aliases'],facts={'level':'another-value'})

    def test_senses_expand_up_to_budget_when_catalog_is_empty(self):
        # 同一俗称全展开会占满候选预算：无样册支撑信息时按优先级收在释义预算内。
        targets = ('绣样 金针','绣样 银针','绣样 铜针','绣样 铁针','绣样 锡针')
        aliases = [{'term':'针盒','target':target,'priority':rank} for rank,target in enumerate(targets,1)]
        result = self.terms('看 针盒',aliases)
        self.assertEqual(len(result.rewrites),3)
        self.assertIn('锡针',result.positive)
        self.assertIn('铁针',result.positive)
        self.assertIn('铜针',result.positive)
        self.assertNotIn('银针',result.positive)
        self.assertNotIn('金针',result.positive)

    def sense_catalog(self):
        aliases = [{'term':'针盒','target':'绣样 盘金','priority':5},
                   {'term':'针盒','target':'绣样 平针','priority':9}]
        rows = {
            'book-pan': make_book('book-pan',label='盘金样册',tags=['盘金','绣样'],families=['metal-thread']),
            'book-ping': make_book('book-ping',label='平针样册',tags=['平针','绣样'],families=['flat-stitch']),
        }
        return aliases, rows

    def test_conditions_pin_the_single_supported_sense(self):
        # 难度、针法和材料包条件只支持一种释义时，就用这个释义召回。
        aliases, rows = self.sense_catalog()
        facts = {'level':1,'families':['metal-thread'],'include_kit':False}
        result = self.terms('看 针盒',aliases,rows=rows,facts=facts)
        self.assertEqual(set(result.positive),{'绣样','盘金'})
        other = self.terms('看 针盒',aliases,rows=rows,
                           facts={'level':1,'families':['flat-stitch'],'include_kit':False})
        self.assertEqual(set(other.positive),{'绣样','平针'})
        both = self.terms('看 针盒',aliases,rows=rows,
                          facts={'level':1,'families':['metal-thread','flat-stitch'],'include_kit':False})
        self.assertIn('盘金',both.positive)
        self.assertIn('平针',both.positive)

    def test_kit_condition_counts_toward_sense_support(self):
        aliases, rows = self.sense_catalog()
        rows['book-ping']['fields']['kit'] = True
        facts = {'level':1,'families':['metal-thread','flat-stitch'],'include_kit':False}
        result = self.terms('看 针盒',aliases,rows=rows,facts=facts)
        self.assertEqual(set(result.positive),{'绣样','盘金'})
        with_kit = self.terms('看 针盒',aliases,rows=rows,facts={**facts,'include_kit':True})
        self.assertIn('平针',with_kit.positive)
        self.assertIn('盘金',with_kit.positive)

    def test_sense_support_follows_the_current_catalog(self):
        # 样册停发后旧召回依据失效：释义支撑按当前目录重算。
        aliases, rows = self.sense_catalog()
        facts = {'level':1,'families':['metal-thread','flat-stitch'],'include_kit':False}
        pan_only = self.terms('看 针盒',aliases,rows={'book-pan':rows['book-pan']},facts=facts)
        self.assertEqual(set(pan_only.positive),{'绣样','盘金'})
        ping_only = self.terms('看 针盒',aliases,rows={'book-ping':rows['book-ping']},facts=facts)
        self.assertEqual(set(ping_only.positive),{'绣样','平针'})

    def test_unsupported_senses_fall_back_to_priority_budget(self):
        aliases, _ = self.sense_catalog()
        rows = {'paper-cuts': make_book('paper-cuts',label='剪纸样册',tags=['剪纸'],families=['outline'])}
        result = self.terms('看 针盒',aliases,rows=rows,
                            facts={'level':1,'families':['outline'],'include_kit':False})
        self.assertIn('盘金',result.positive)
        self.assertIn('平针',result.positive)
