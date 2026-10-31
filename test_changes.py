import unittest
from changes import inventory, compare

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
if __name__=='__main__':unittest.main()
