from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))

from stitchcards.desk import Desk, principal
from stitchcards.domain import sample_document


def make_book(key, *, label, tags, families, level=1, stock=5, kit=False, freshness=1, body='绣样领取说明',
              opens=0, closes=4_102_444_800, audience=('reader','reviewer')):
    return {
        'key': key, 'revision': 1, 'label': label, 'body': body, 'market': 'guild',
        'group': 'test', 'opens': opens, 'closes': closes, 'audience': list(audience),
        'tags': list(tags),
        'fields': {'claim_cap': 3, 'freshness': freshness, 'kit': kit, 'level': level,
                   'stock': stock, 'families': list(families)},
    }


class Workspace(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name)/'desk.sqlite3'
        self.desk = Desk(self.path)
        self.case = sample_document()
        self.at = self.case['at']
        self.reader = principal('reader','testing-desk')
        self.operator = principal('operator','testing-owner')

    def install_catalog(self):
        self.desk.stage(self.case['feed'])
        return self.desk.release({'batch':self.case['feed']['batch'],'expected':0,'aliases':self.case['aliases'],'at':self.at})

    def install_books(self, rows, aliases=()):
        staged = self.desk.stage({'batch':'custom-feed','rows':list(rows)})
        return self.desk.release({'batch':staged['batch'],'expected':0,'aliases':list(aliases),'at':self.at})

    def install_observations(self):
        return [self.desk.update(note) for note in self.case['before']]
