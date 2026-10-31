import datetime as dt
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('service',Path(__file__).with_name('service.py'))
s=importlib.util.module_from_spec(spec);spec.loader.exec_module(s)

class ServiceTests(unittest.TestCase):
 def test_schedule_catches_up_after_sleep(self):
  now=dt.datetime(2026,10,31,12,tzinfo=s.TZ)
  self.assertTrue(s.due(now,{'time':'2026-10-30T09:35:00+03:00'},{}))
  self.assertFalse(s.due(now,{'time':'2026-10-31T09:35:00+03:00'},{}))
  self.assertFalse(s.due(now.replace(hour=9,minute=29),{},{}))
 def test_failed_run_retries_after_one_hour(self):
  now=dt.datetime(2026,10,31,12,tzinfo=s.TZ)
  self.assertFalse(s.due(now,{}, {'attempt':(now-dt.timedelta(minutes=20)).isoformat()}))
  self.assertTrue(s.due(now,{}, {'attempt':(now-dt.timedelta(minutes=61)).isoformat()}))
 def test_failure_preserves_snapshot_and_exposes_error(self):
  with tempfile.TemporaryDirectory() as d:
   app=Path(d);snapshot={'time':'2026-10-30T09:35:00+03:00'};(app/'latest.json').write_text(json.dumps(snapshot))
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

if __name__=='__main__':unittest.main()
