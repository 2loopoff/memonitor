"""Synthetic tests for scanning, scheduling, changes and release safety."""
import contextlib
import datetime as dt
import importlib.util
import io
import json
import plistlib
import tempfile
import os
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import manage
import service
import storage_app
from storage_app import inventory, compare

app = storage_app
s = service
spec = importlib.util.spec_from_file_location('check_release', Path(__file__).parent / 'scripts/check_release.py')
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)

class AccountingTests(unittest.TestCase):
 def test_relative_root_is_not_its_own_child(self):
  g={'Documents':200000000,'Documents/A':140000000,'Documents/B':60000000};n=app.directory('Documents',200000000,g,'Documents');self.assertEqual([c['name'] for c in n['children']],['A','B'])
 def test_remainder_excludes_children(self):
  g={'/x/a':140000000};n=app.directory('X',200000000,g,'/x');self.assertEqual(sum(c['bytes'] for c in n['children']),200000000)
 def test_stable_routes_after_order_changes(self):
  def s(values):
   n=app.leaf('root',sum(values));n['children']=[app.leaf('A',values[0]),app.leaf('B',values[1])];return app.finish({'physical':sum(values),'tree':n})
  a=s([10,20]);b=s([20,10]);self.assertEqual({c['name']:c['id'] for c in a['tree']['children']},{c['name']:c['id'] for c in b['tree']['children']})
 def test_scan_excludes_symlink_and_cloud(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);(p/'plain').write_bytes(b'x'*4096);(p/'link').symlink_to(p/'plain');(p/'CloudStorage').mkdir();(p/'CloudStorage'/'excluded').write_bytes(b'y'*4096)
   r=app.worker(str(p));self.assertEqual(r['status'],'measured');self.assertFalse(any('excluded' in k or k.endswith('/link') for k in r['groups']));self.assertEqual(r['excluded'],2)
 def test_published_snapshot_totals_and_no_self_children(self):
  root=app.directory('Example',200_000_000,{'/example/a':140_000_000,'/example/b':60_000_000},'/example');s=app.finish({'tree':root,'physical':200_000_000});self.assertEqual(sum(c['bytes'] for c in s['tree']['children']),s['physical']);ids=set()
  def check(n):
   self.assertNotIn(n['id'],ids);ids.add(n['id']);self.assertLessEqual(sum(c['bytes'] for c in n['children']),n['bytes']+1000000)
   for c in n['children']:
    if n.get('path'):self.assertNotEqual(c.get('path'),n['path'])
    check(c)
  check(s['tree'])

class AdaptiveDepthTests(unittest.TestCase):
 def test_threshold_inclusive_and_deep_large_chain(self):
  for size in (99_999_999,100_000_000,100_000_001):
   groups={'/root'+('/child'*n):size for n in range(10)}
   tree=app.directory('root',size,groups,'/root');depth=0
   while tree['children']:tree=tree['children'][0];depth+=1
   self.assertEqual(depth,9 if size>100_000_000 else 0)
 def test_small_sibling_collapsed_without_losing_parent_total(self):
  groups={'/root/big':180_000_000,'/root/big/data':180_000_000,'/root/small':20_000_000,'/root/small/data':20_000_000}
  tree=app.directory('root',200_000_000,groups,'/root')
  self.assertEqual(sum(c['bytes'] for c in tree['children']),200_000_000)
  self.assertTrue(tree['children'][0]['children']);self.assertEqual(tree['children'][1]['children'],[])
 def test_worker_measures_nested_totals_and_retains_only_large_detail(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);deep=p.joinpath(*['nested']*10);deep.mkdir(parents=True)
   (deep/'big').write_bytes(b'x'*16384)
   small=p/'small';small.mkdir();(small/'tiny').write_bytes(b'x'*4096)
   (p/'hardlink').hardlink_to(small/'tiny')
   with patch.object(app,'HOME',p),patch.object(app,'DETAIL_THRESHOLD',8192),patch.object(app,'LIMIT',1):r=app.worker(str(p))
   self.assertEqual(r['status'],'measured')
   self.assertIn(str(deep/'big'),r['groups']);self.assertNotIn(str(small/'tiny'),r['groups'])
   unique={}
   for f in [p,*p.rglob('*')]:
    z=f.lstat();unique[(z.st_dev,z.st_ino)]=z.st_blocks*512
   self.assertEqual(r['bytes'],sum(unique.values()))
   self.assertIn(str(deep/'big'),r['files'])
 def test_depth_limit_and_access_error_are_partial(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);(p/'child').mkdir();(p/'child'/'data').write_bytes(b'x'*4096)
   with patch.object(app,'HOME',p),patch.object(app,'MAX_DEPTH',1):r=app.worker(str(p))
   self.assertEqual(r['status'],'partial');self.assertTrue(r['limited'])
   with patch.object(app,'HOME',p),patch.object(app.os,'scandir',side_effect=PermissionError):r=app.worker(str(p))
   self.assertEqual(r['status'],'partial');self.assertEqual(r['errors'],1)
 def test_expanding_old_small_folder_is_not_new_data(self):
  def inv(size,groups):
   return inventory([{'path':'/root','status':'measured','detail_threshold':100_000_000,'detail_depth':64,'groups':{'/root':size,**groups},'kinds':{p:'directory' for p in ['/root',*groups]}}])
  old=inv(80_000_000,{});new=inv(120_000_000,{'/root/child':120_000_000})
  c=compare(old,new,'a','b')
  self.assertEqual([r['path'] for r in c['rows']],['/root']);self.assertEqual(c['unverified'],1)
 def test_legacy_typed_depth_is_not_new_directory(self):
  old=inventory([{'path':'/root','status':'measured','groups':{'/root':200_000_000},'kinds':{'/root':'directory'}}])
  path='/root/a/b/c/d/e/f'
  new=inventory([{'path':'/root','status':'measured','detail_depth':64,'groups':{path:200_000_000},'kinds':{path:'directory'}}])
  self.assertEqual(compare(old,new,'a','b')['rows'],[])

class ServiceTests(unittest.TestCase):
 def test_schedule_catches_up_after_sleep(self):
  now=dt.datetime(2026,10,31,12).astimezone()
  self.assertTrue(s.due(now,{'time':(now-dt.timedelta(days=1)).isoformat()},{}))
  self.assertFalse(s.due(now,{'time':now.isoformat()},{}))
  self.assertFalse(s.due(now.replace(hour=9,minute=29),{},{}))
 def test_schedule_follows_local_day_and_zone_changes(self):
  instant=dt.datetime(2026,1,1,0,15,tzinfo=dt.timezone.utc)
  try:
   with patch.dict(os.environ,{'TZ':'America/Los_Angeles'}):
    time.tzset()
    self.assertEqual(dt.datetime.fromisoformat(s.stamp()).utcoffset(),dt.datetime.now().astimezone().utcoffset())
    latest={'time':instant.isoformat()}
    self.assertTrue(s.due(dt.datetime(2026,1,1,9,30).astimezone(),latest,{}))
    os.environ['TZ']='Asia/Tokyo'
    time.tzset()
    self.assertFalse(s.due(dt.datetime(2026,1,1,9,30).astimezone(),latest,{}))
    self.assertEqual(dt.datetime.fromisoformat(app.now()).utcoffset(),dt.timedelta(hours=9))
  finally:
   time.tzset()
 def test_history_orders_repeated_hour_by_instant(self):
  earlier=Path('2026-11-01T01-55-00-04-00.json')
  later=Path('2026-11-01T01-05-00-05-00.json')
  self.assertLess(app.snapshot_time(earlier),app.snapshot_time(later))
  self.assertEqual(app.snapshot_time(Path('2026-11-01T11-35-00+05-30.json')),app.snapshot_time(later))
 def test_failed_run_retries_after_one_hour(self):
  now=dt.datetime(2026,10,31,12).astimezone()
  self.assertFalse(s.due(now,{}, {'attempt':(now-dt.timedelta(minutes=20)).isoformat()}))
  self.assertTrue(s.due(now,{}, {'attempt':(now-dt.timedelta(minutes=61)).isoformat()}))
 def test_failure_preserves_snapshot_and_exposes_error(self):
  with tempfile.TemporaryDirectory() as d:
   app=Path(d);snapshot={'time':'2026-10-30T09:35:00+00:00'};(app/'latest.json').write_text(json.dumps(snapshot))
   with patch.object(s,'APP',app),patch.object(s,'DATA_DIR',app),patch.object(s,'STATE',app/'state.json'):
    c=s.Controller();c.state['attempt']=s.stamp()
    with patch.object(s.subprocess,'Popen',side_effect=OSError('test failure')):c.run()
    self.assertIsNotNone(c.status()['error']);self.assertEqual(c.status()['latest'],snapshot['time']);self.assertFalse(c.status()['running'])
 def test_duplicate_refresh_is_rejected(self):
  with tempfile.TemporaryDirectory() as d,patch.object(s,'STATE',Path(d)/'state.json'):
   c=s.Controller()
   with patch.object(s.threading,'Thread') as thread:
    self.assertTrue(c.start('manual'));self.assertFalse(c.start('manual'));self.assertEqual(thread.call_count,1)
 def test_interrupted_run_is_not_reported_as_running(self):
  with tempfile.TemporaryDirectory() as d:
   state=Path(d)/'state.json';state.write_text('{"running":true}')
   with patch.object(s,'STATE',state):
    c=s.Controller();self.assertFalse(c.state['running']);self.assertIsNotNone(c.state['error'])

class ChangeTests(unittest.TestCase):
 def inv(self,size,complete=True,kind='file',path='/root/a',identity='1:2'):
  return {'entries':{path:{'bytes':size,'kind':kind,'root':'/root','identity':identity}},'roots':{'/root':{'complete':complete,'files_complete':True,'typed':True}},'bases':[]}
 def test_growth_with_exact_file_stats(self):
  c=compare(self.inv(2000000,False),self.inv(5000000,False),'a','b')
  self.assertEqual(c['rows'][0]['delta'],3000000)
 def test_partial_directory_is_not_growth(self):
  c=compare(self.inv(2000000,False,'directory'),self.inv(5000000,True,'directory'),'a','b')
  self.assertEqual(c['rows'],[]);self.assertEqual(c['unverified'],1)
 def test_new_observation_needs_complete_old_scan(self):
  c=compare(self.inv(2000000,False),self.inv(5000000,path='/root/b',identity='1:3'),'a','b')
  self.assertEqual(c['rows'],[])
 def test_first_seen_is_not_claimed_as_growth_from_zero(self):
  c=compare(self.inv(2000000),self.inv(5000000,path='/root/b',identity='1:3'),'a','b')
  self.assertEqual(c['rows'][0]['status'],'first_seen');self.assertIsNone(c['rows'][0]['delta']);self.assertIsNone(c['rows'][0]['before'])
 def test_rename_is_not_new_space(self):
  self.assertEqual(compare(self.inv(2000000),self.inv(2000000,path='/root/b'),'a','b')['rows'],[])
 def test_replacement_is_not_growth(self):
  self.assertEqual(compare(self.inv(2000000),self.inv(8000000,identity='1:3'),'a','b')['rows'],[])
 def test_legacy_deep_absence_not_claimed_new(self):
  before=self.inv(2000000);before['roots']['/root']['typed']=False
  after=self.inv(8000000,path='/root/a/b/c/d/e/f',identity='1:3')
  self.assertEqual(compare(before,after,'a','b')['rows'],[])
 def test_inventory_preserves_deep_files(self):
  i=inventory([{'path':'/root','status':'measured','groups':{'/root':5e6},'kinds':{'/root':'directory'},'files':{'/root/a/b/c/d/e/f':{'bytes':5e6,'identity':'1:2'}}}])
  self.assertEqual(i['entries']['/root/a/b/c/d/e/f']['kind'],'file')

class PackagingTests(unittest.TestCase):
 def test_runtime_and_screenshots_are_not_release_files(self):
  for path in ('latest.json','index.html','service-state.json','preview.jpg','snapshots/test.json','local.plist','.env'):
   self.assertIn('file is not allowlisted',audit.findings(path,b'{}'))
 def test_private_path_and_token_are_blocked(self):
  home_path='/'+ 'Users'+'/'+ 'private-person'+'/file'
  token='gh'+'p_'+'a'*36
  self.assertIn('personal absolute path',audit.findings('README.md',home_path.encode()))
  self.assertIn('GitHub token',audit.findings('README.md',token.encode()))
 def test_regular_documentation_passes(self):
  self.assertEqual(audit.findings('README.md',b'Local-only storage monitor.'),[])
 def test_generated_installer_uses_supplied_locations(self):
  p=manage.configuration(Path('/example/app'),'/example/python',Path('/example/data'))
  self.assertEqual(plistlib.loads(plistlib.dumps(p))['ProgramArguments'],['/example/python','/example/app/service.py'])
  self.assertEqual(p['EnvironmentVariables']['MEMONITOR_DATA_DIR'],'/example/data')
 def test_status_uses_runtime_not_source_folder(self):
  with tempfile.TemporaryDirectory() as tmp:
   data=Path(tmp);(data/'latest.json').write_text('{"time":"2026-01-01T10:00:00+03:00"}')
   with patch.object(service,'DATA_DIR',data),patch.object(service,'STATE',data/'state.json'):
    self.assertEqual(service.Controller().status()['latest'],'2026-01-01T10:00:00+03:00')
 def test_render_writes_only_runtime_and_strips_inventory(self):
  with tempfile.TemporaryDirectory() as tmp:
   data=Path(tmp)
   snapshot={'time':'2026-01-01T10:00:00+03:00','physical':10_000_000,'free':3_000_000,'status':'partial','limitations':'Synthetic test','tree':storage_app.leaf('Example disk',10_000_000),'inventory':{'private_marker':'not-for-html'}}
   snapshot['tree']['children']=[storage_app.leaf('Example files',7_000_000),storage_app.leaf('Free',3_000_000)]
   with patch.object(storage_app,'DATA_DIR',data),contextlib.redirect_stdout(io.StringIO()):
    storage_app.render(storage_app.finish(snapshot))
   self.assertTrue((data/'index.html').exists())
   self.assertIn('Example disk',(data/'index.html').read_text())
   self.assertNotIn('not-for-html',(data/'index.html').read_text())
   self.assertIn('inventory',json.loads((data/'latest.json').read_text()))
 def test_first_launch_serves_placeholder_without_private_snapshot(self):
  with tempfile.TemporaryDirectory() as tmp,patch.object(service,'DATA_DIR',Path(tmp)):
   handler=object.__new__(service.Handler);handler.headers={'Host':'127.0.0.1:8767'};handler.path='/'
   with patch.object(handler,'reply') as reply:
    handler.do_GET()
   self.assertEqual(reply.call_args.args[0],200)
   self.assertIn('No snapshots yet'.encode(),reply.call_args.args[1])

class ReleaseTests(unittest.TestCase):
 def test_backend_and_docs_are_english(self):
  import re
  root=Path(__file__).parent
  for name in ('storage_app.py','service.py','README.md'):
   with self.subTest(file=name):
    self.assertIsNone(re.search(r'[\u0400-\u04ff]',(root/name).read_text()))
 def test_dashboard_translates_static_controls_and_accessible_labels(self):
  import re
  template=(Path(__file__).parent/'template.html').read_text()
  labels=re.findall(r'data-i18n>([^<]+)<|(?:aria-label|placeholder)="([^"]+)"',template)
  labels={a or b for a,b in labels}
  translations=json.loads(template.split('const translations=',1)[1].split('};',1)[0]+'}')
  self.assertIn('Disk usage',labels)
  self.assertFalse(labels-translations.keys())
  self.assertTrue(all(translations[key] for key in labels))
 def test_retired_files_allowed_only_in_history(self):
  self.assertIn('file is not allowlisted',audit.findings('PRIVACY.md',b'Old documentation'))
  self.assertEqual(audit.findings('PRIVACY.md',b'Old documentation',historical=True),[])

if __name__ == '__main__':
    unittest.main()
