"""Inert registry and prospectively versioned measurement wrappers. No provider, journal or real case inputs."""
import copy,hashlib,json,unittest
from pathlib import Path
from unittest.mock import patch
import typed_source_public as p
ROOT=Path(__file__).resolve().parents[3]
DIR='.github/rca-measurement/typed-source-v2/remaining-8419eccca'
OLD='0bfa40b87988ea3e3f88c176009781aaf92188d84fd5937311135a2ef538db6a'
NEW='4eaf8684086aac5f4f91d4c09b09f9e76b17d2e0054c100e1cdd11c2754458c9';AM='049872a5b2107b185a0ee0b00c60ac1dfbac9f538dc5135120812a473ba9ffab';INDEX='f12956e5c2069523c4c40b7b31d818e81e390c8ef89fe74197e46c70bb633500'
def read(path,h):
    b=(ROOT/path).read_bytes();assert hashlib.sha256(b).hexdigest()==h;return json.loads(b)
class RemainingMeasurement(unittest.TestCase):
    def test_old_registry_unchanged_and_disjoint_v2(self):
        self.assertEqual((len(p.REGISTERED),p.digest(p.REGISTERED)),(8,OLD))
        self.assertEqual((len(p.LAYOUT_V2_REGISTERED),p.digest(p.LAYOUT_V2_REGISTERED)),(4,NEW))
        self.assertFalse(set(p.REGISTERED)&set(p.LAYOUT_V2_REGISTERED))
    def test_four_frozen_science_sources_and_opt_in(self):
        amendment=read(DIR+'/amendment.json',AM);index=read(DIR+'/index.json',INDEX)
        self.assertEqual(index['amendment_sha256'],AM); self.assertEqual(index['native_funding_grants_created'],0)
        self.assertEqual([r['label'] for r in index['records']],['P3','P4','M2-1','M2-2'])
        for r in index['records']:
            w=read(r['v2_wrapper_path'],r['v2_wrapper_sha256']);s=w['study'];rev=s['code_revision'];role=p.registration(w,rev)
            self.assertIs(type(role),int);self.assertEqual(role,r['role']);self.assertTrue(p.layout_v2_registered(w,role))
            a=next(k for k in amendment['remaining_only'] if k['label']==r['label']);self.assertEqual(s['plan_id'],a['old_study']);self.assertEqual(a['old_wrapper_sha256'],w['registration_provenance']['original_wrapper_sha256'])
            self.assertEqual(p.digest(s),r['v2_native_science_document_sha256']);self.assertEqual(p.digest(w['cohort']),r['v2_cohort_sha256'])
            self.assertIsNone(r['paid_authority']);self.assertFalse(r['registered_in_native_accounting'])
            with patch.object(p,'LAYOUT_V2_REGISTERED',{}): self.assertIsNone(p.registration(w,rev))
            for fn in (lambda q:q['registration_provenance'].pop('typed_source_observer_layout'),lambda q:q['study'].update(shared_output_protocol=False),lambda q:q['study'].update(seed=0),lambda q:q.update(plan_id=a['old_native_batch_id'])):
                z=copy.deepcopy(w);fn(z);self.assertIsNone(p.registration(z,rev))
    def test_provenance_does_not_grant_a_forged_or_cross_space_wrapper(self):
        i=read(DIR+'/index.json',INDEX)['records'][0];w=read(i['v2_wrapper_path'],i['v2_wrapper_sha256']);d=p.digest(w);rev=w['study']['code_revision']
        validrow=copy.deepcopy(p.LAYOUT_V2_REGISTERED[d])
        with patch.object(p,'LAYOUT_V2_REGISTERED',{}),patch.object(p,'REGISTERED',{d:validrow}):self.assertIsNone(p.registration(w,rev))
if __name__=='__main__':unittest.main()
