import sys,tempfile,unittest,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'core'))
from request_trust import (visible_destinations, RequestTrust, observe, read_private,
                           save_destination, records_for, pending_request, respond)

class Connections(unittest.TestCase):
    def test_only_observed_and_pending(self):
        a='https://nas:5001/webapi/entry.cgi'; b='https://other:5001/webapi/entry.cgi'
        self.assertEqual(visible_destinations({}),[])
        self.assertEqual(visible_destinations({a:{'seen':1},b:{'seen':2}}),[b,a])
        self.assertEqual(visible_destinations({b:{'seen':2}},{'endpoint':a}),[a,b])
    def test_old_candidate_approval_hidden_until_request(self):
        with tempfile.TemporaryDirectory() as t:
            config=Path(t)/'config'; state=Path(t)/'state'; ep='https://nas:5001/webapi/entry.cgi'
            save_destination(config,ep,'a'*64,None)
            self.assertEqual(visible_destinations(read_private(state/'observed-destinations.json',{})),[])
            trust=RequestTrust(config,state)
            self.assertEqual(trust.authorize(ep).fingerprint,bytes.fromhex('a'*64))
            self.assertEqual(visible_destinations(read_private(state/'observed-destinations.json',{})),[ep])
    def test_late_approval_requires_fresh_request(self):
        with tempfile.TemporaryDirectory() as t:
            config=Path(t)/'config'; state=Path(t)/'state'; ep='https://nas:5001/webapi/entry.cgi'
            trust=RequestTrust(config,state)
            with self.assertRaises(ValueError): trust.authorize(ep,.01)
            self.assertIsNone(pending_request(state)); self.assertIsNone(trust.policy(ep))
            save_destination(config,ep,'a'*64,records_for(config).get(ep))
            self.assertFalse((state/'destination-response.json').exists())
            self.assertEqual(trust.authorize(ep).fingerprint,bytes.fromhex('a'*64))
