import importlib.util,json,tempfile,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('app',Path(__file__).with_name('storage_app.py'));app=importlib.util.module_from_spec(spec);spec.loader.exec_module(app)
class AccountingTests(unittest.TestCase):
 def test_relative_root_is_not_its_own_child(self):
  g={'Documents':10000000,'Documents/A':7000000,'Documents/B':3000000};n=app.directory('Documents',10000000,g,'Documents');self.assertEqual([c['name'] for c in n['children']],['A','B'])
 def test_remainder_excludes_children(self):
  g={'/x/a':7000000};n=app.directory('X',10000000,g,'/x');self.assertEqual(sum(c['bytes'] for c in n['children']),10000000)
 def test_stable_routes_after_order_changes(self):
  def s(values):
   n=app.leaf('root',sum(values));n['children']=[app.leaf('A',values[0]),app.leaf('B',values[1])];return app.finish({'physical':sum(values),'tree':n})
  a=s([10,20]);b=s([20,10]);self.assertEqual({c['name']:c['id'] for c in a['tree']['children']},{c['name']:c['id'] for c in b['tree']['children']})
 def test_scan_excludes_symlink_and_cloud(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);(p/'plain').write_bytes(b'x'*4096);(p/'link').symlink_to(p/'plain');(p/'CloudStorage').mkdir();(p/'CloudStorage'/'excluded').write_bytes(b'y'*4096)
   r=app.worker(str(p));self.assertEqual(r['status'],'measured');self.assertFalse(any('excluded' in k or k.endswith('/link') for k in r['groups']));self.assertEqual(r['excluded'],2)
 def test_published_snapshot_totals_and_no_self_children(self):
  root=app.directory('Example',10_000_000,{'/example/a':7_000_000,'/example/b':3_000_000},'/example');s=app.finish({'tree':root,'physical':10_000_000});self.assertEqual(sum(c['bytes'] for c in s['tree']['children']),s['physical']);ids=set()
  def check(n):
   self.assertNotIn(n['id'],ids);ids.add(n['id']);self.assertLessEqual(sum(c['bytes'] for c in n['children']),n['bytes']+1000000)
   for c in n['children']:
    if n.get('path'):self.assertNotEqual(c.get('path'),n['path'])
    check(c)
  check(s['tree'])
if __name__=='__main__':unittest.main()
