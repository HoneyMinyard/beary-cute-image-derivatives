import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
from PIL import Image
import sync_images as sync
from encoder import canonical_url

BASE='https://github.com/HoneyMinyard/TBC-Images-Dump/blob/main/Tops/{}.png?raw=true'
def url(name):return BASE.format(name)
def cat(*names):return {'products':[{'mainImage':url(n),'additionalImages':[],'customer':'NEVER_PUBLISH','Cost':'NEVER_PUBLISH'} for n in names]}
def png(color='red',size=(640,480)):
 im=Image.new('RGBA',size,color);out=io.BytesIO();im.save(out,'PNG');return out.getvalue()
def ok(*args):return png(),{'ETag':'v1','Last-Modified':'Yesterday'}
class Automation(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.cfg=sync.config('config.json')
 def tearDown(self):self.temp.cleanup()
 def run_sync(self,data=None,now=100,fetcher=ok,**policy):return sync.run_sync(self.root,data or cat('A'),{**self.cfg,**policy},fetcher=fetcher,now=now)
 def manifest(self):return json.loads((self.root/'public/manifest.json').read_text())
 def test_new_discovery_lossless_aspect_and_alpha(self):
  report=self.run_sync(fetcher=lambda *a:(png((17,42,191,83)),{}));self.assertEqual(report['generated'],1)
  entry=next(iter(self.manifest()['images'].values()));self.assertEqual(entry['encoding'],'lossless')
  for edge,expected in [('320',(320,240)),('640',(640,480)),('1280',(640,480))]:
   with Image.open(self.root/'public'/entry['sizes'][edge]) as image:self.assertEqual(image.size,expected)
  with Image.open(self.root/'public'/entry['sizes']['1280']) as image:self.assertEqual(image.convert('RGBA').tobytes(),Image.open(io.BytesIO(png((17,42,191,83)))).tobytes())
 def test_new_product_incremental(self):
  self.run_sync();calls=[]
  report=self.run_sync(cat('A','B'),now=200,fetcher=lambda u,h:(calls.append(u) or png(),{}))
  self.assertEqual(report['generated'],1);self.assertEqual(calls,[canonical_url(url('B'))])
 def test_daily_304_reuses_images(self):
  self.run_sync()
  def unchanged(u,h):self.assertEqual(h['If-None-Match'],'v1');return None,{'ETag':'v1'}
  with patch.object(sync,'derivatives',wraps=sync.derivatives) as enc:
   r=self.run_sync(now=100000,fetcher=unchanged);self.assertEqual(r['unchanged'],1);enc.assert_not_called()
 def test_identical_body_new_etag_not_reencoded(self):
  self.run_sync()
  with patch.object(sync,'derivatives',wraps=sync.derivatives) as enc:
   self.run_sync(now=100000,fetcher=lambda *a:(png(),{'ETag':'v2'}));enc.assert_not_called()
 def test_replaced_source_gets_new_content_paths(self):
  self.run_sync();before=self.manifest();self.run_sync(now=100000,fetcher=lambda *a:(png('blue'),{'ETag':'v2'}))
  self.assertNotEqual(before['images'],self.manifest()['images']);self.assertEqual(len(list((self.root/'public/images').glob('*.webp'))),6)
 def test_failures_keep_success_no_raw_details(self):
  self.run_sync();before=self.manifest()['images']
  def fail(*a):raise RuntimeError('PRIVATE_TOKEN_NEVER_PUBLISH')
  r=self.run_sync(now=100000,fetcher=fail);self.assertEqual(r['failed'],1);self.assertEqual(self.manifest()['images'],before)
  for p in [self.root/'control/state.json',self.root/'public/health.json',self.root/'public/manifest.json']:
   self.assertNotIn('NEVER_PUBLISH',p.read_text())
  self.assertEqual(self.run_sync(now=200000)['failed'],0)
 def test_corrupt_and_missing_derivatives_repaired(self):
  self.run_sync();entry=next(iter(self.manifest()['images'].values()));p=self.root/'public'/entry['sizes']['640'];p.write_bytes(b'corrupt')
  self.run_sync(now=200);Image.open(p).verify();p.unlink();self.run_sync(now=300);Image.open(p).verify()
 def test_empty_catalogue_does_not_clear_or_retire(self):
  self.run_sync();before=(self.root/'public/manifest.json').read_bytes()
  with self.assertRaises(ValueError):self.run_sync({'products':[]},now=100000)
  self.assertEqual((self.root/'public/manifest.json').read_bytes(),before)
 def test_bounded_failures_do_not_starve_new_images(self):
  def selective(u,h):
   if 'broken' in u:raise RuntimeError('network')
   return ok()
  data=cat('A-broken','B-broken','C-valid')
  self.run_sync(data,fetcher=selective,max_sources_per_run=2)
  self.assertEqual(self.run_sync(data,fetcher=selective,max_sources_per_run=2,now=200)['generated'],1)
 def test_storage_warning_and_stop(self):
  self.run_sync();before=self.manifest()['images']
  r=self.run_sync(cat('A','B'),now=200,storage_warning_bytes=1,storage_stop_bytes=2)
  self.assertIn('generation_paused_storage_limit',r['warnings']);self.assertEqual(self.manifest()['images'],before)
 def test_run_budget_rejects_staged_outputs(self):
  r=self.run_sync(max_run_generated_bytes=1);self.assertEqual(r['generated'],0);self.assertEqual(self.manifest()['images'],{})
  self.assertEqual(list((self.root/'public').rglob('*.webp')),[])
 def test_projected_git_history_budget(self):
  r=self.run_sync(git_history_stop_bytes=1048577);self.assertEqual(r['generated'],0)
 def test_retirement_quarantine_restore(self):
  self.run_sync(cat('A','B'),fetcher=lambda u,h:(png('blue' if '/B.' in u else 'red'),{}))
  self.run_sync(cat('A'),now=1000,retire_after_days=1)
  self.run_sync(cat('A'),now=2000,retire_after_days=1)
  r=self.run_sync(cat('A'),now=100000,retire_after_days=1)
  self.assertEqual(r['retired'],1);self.assertEqual(len(list((self.root/'public/images').glob('*.webp'))),6)
  r=self.run_sync(cat('A','B'),now=100100);self.assertEqual(r['restored'],1)
 def test_large_catalogue_drop_blocks_retirement_and_purge(self):
  self.run_sync(cat('A','B','C'));r=self.run_sync(cat('A'),now=10000000,retire_after_days=1)
  self.assertFalse(r['cleanupAllowed']);self.assertEqual(len(self.manifest()['images']),3)
  with self.assertRaises(ValueError):sync.purge(self.root,self.cfg,now=10000000)
 def test_manual_purge_only_after_grace_protects_shared_active(self):
  self.run_sync(cat('A','B')) # Same image bytes -> same 3 files shared by both URLs.
  for t in [1000,2000,100000]:self.run_sync(cat('A'),now=t,retire_after_days=1)
  self.run_sync(cat('A'),now=6000000,retire_after_days=1)
  r=sync.purge(self.root,self.cfg,apply=True,now=6000000);self.assertEqual(r['eligibleFiles'],0)
  self.assertEqual(len(list((self.root/'public/images').glob('*.webp'))),3)
 def test_manual_purge_plan_and_apply_old_replacement(self):
  self.run_sync();self.run_sync(now=100000,fetcher=lambda *a:(png('blue'),{}))
  self.run_sync(now=3000000,fetcher=lambda *a:(png('blue'),{}))
  plan=sync.purge(self.root,self.cfg,now=3000000);self.assertEqual(plan['eligibleFiles'],3);self.assertFalse(plan['applied'])
  self.assertEqual(len(list((self.root/'public/images').glob('*.webp'))),6)
  sync.purge(self.root,self.cfg,apply=True,now=3000000);self.assertEqual(len(list((self.root/'public/images').glob('*.webp'))),3)
 def test_purge_requires_fresh_scan(self):
  self.run_sync()
  with self.assertRaises(ValueError):sync.purge(self.root,self.cfg,apply=True,now=100000)
 def test_path_traversal_and_symlink_rejected(self):
  public=self.root/'public';public.mkdir()
  for rel in ['../original.png','/tmp/file','images/bad.webp']:
   with self.assertRaises(ValueError):sync.safe_path(public,rel)
  target=public/'images'/('a'*64+'-320-lossless.webp');target.parent.mkdir();target.symlink_to(self.root/'outside')
  with self.assertRaises(ValueError):sync.safe_path(public,'images/'+target.name)
 def test_provider_independent_export(self):
  self.run_sync();target=self.root/'exports/new';r=sync.export_bundle(self.root,target);self.assertEqual(r['exportedSources'],1)
  for item in json.loads((target/'manifest.json').read_text())['images'].values():
   for rel in item['sizes'].values():self.assertTrue((target/rel).is_file());self.assertFalse(rel.startswith('http'))
 def test_transient_retry_bounded(self):
  delays=[];error=urllib.error.HTTPError('https://example.invalid',503,'unavailable',{},None)
  with patch.object(sync,'fetch_bytes',side_effect=[error,error,(b'ok',{})]) as fetch:
   self.assertEqual(sync.download(canonical_url(url('A')),{},self.cfg,sleep=delays.append)[0],b'ok');self.assertEqual(fetch.call_count,3)
  self.assertEqual(delays,[1,2])
 def test_permanent_errors_not_retried(self):
  error=urllib.error.HTTPError('https://example.invalid',404,'missing',{},None)
  with patch.object(sync,'fetch_bytes',side_effect=error) as fetch:
   with self.assertRaises(urllib.error.HTTPError):sync.download(canonical_url(url('A')),{},self.cfg,sleep=lambda _:None)
   self.assertEqual(fetch.call_count,1)
 def test_policy_validation(self):
  c={**self.cfg,'max_run_seconds':999999};p=self.root/'config.json';p.write_text(json.dumps(c))
  with self.assertRaises(ValueError):sync.config(p)
 def test_icc_profile_retained(self):
  from PIL import ImageCms
  profile=ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
  im=Image.new('RGB',(20,30),'green');out=io.BytesIO();im.save(out,'PNG',icc_profile=profile)
  self.run_sync(fetcher=lambda *a:(out.getvalue(),{}))
  for rel in next(iter(self.manifest()['images'].values()))['sizes'].values():
   with Image.open(self.root/'public'/rel) as result:self.assertEqual(result.info['icc_profile'],profile)
 def test_run_time_budget_stops_before_new_download(self):
  with patch.object(sync.time,'monotonic',side_effect=[0,99999]):
   r=self.run_sync()
  self.assertEqual(r['attempted'],0);self.assertIn('generation_paused_run_time_budget',r['warnings'])
 def test_manifest_contract_and_workflow_guards(self):
  self.run_sync();data=self.manifest();self.assertEqual(data['version'],1)
  for entry in data['images'].values():
   self.assertEqual(set(entry['sizes']),{'320','640','1280'})
   self.assertEqual(set(entry['dimensions']),set(entry['sizes']))
   self.assertTrue(all(entry['dimensions'][s]['width']>0 for s in entry['sizes']))
  text=Path('.github/workflows/optimize-images.yml').read_text()
  for requirement in ["github.event.repository.private == false","github.repository != 'HoneyMinyard/TBC-Images-Dump'",'confirm_delete','fetch-depth: 0','ubuntu-latest']:
   self.assertIn(requirement,text)
  self.assertNotIn('upload-artifact',text)
 def test_supported_filename_encoding(self):
  self.assertIn('Blue%20Top%2BDetails',canonical_url(url('Blue%20Top+Details')))
  for bad in ['https://evil.invalid/a.png',url('%2e%2e/secret'),url('Invalid%ZZ'),url('%E0%A4%A'),'https://u:p@github.com/HoneyMinyard/TBC-Images-Dump/blob/main/A.png']:
   self.assertIsNone(canonical_url(bad))
if __name__=='__main__':unittest.main()
