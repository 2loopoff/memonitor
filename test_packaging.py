import importlib.util
import plistlib
import contextlib
import io
import json
import storage_app
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import manage
import service

spec=importlib.util.spec_from_file_location('check_release',Path(__file__).parent/'scripts/check_release.py')
audit=importlib.util.module_from_spec(spec);spec.loader.exec_module(audit)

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
   self.assertIn('Нет замеров'.encode(),reply.call_args.args[1])
if __name__=='__main__':unittest.main()
