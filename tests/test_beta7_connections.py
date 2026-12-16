import json, tempfile, unittest, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'core'))
from request_trust import RequestTrust, observe, read_private, save_destination, records_for, clear_warning, atomic
from firefox_trust import candidates
from browser_discovery import EXTENSION

class Connections(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup); self.root=Path(temp.name)
        self.config=self.root/'config'; self.state=self.root/'state'; self.a='https://nas:5001/webapi/entry.cgi'; self.b='https://other:5001/webapi/entry.cgi'
    def test_proactive_and_forget(self):
        save_destination(self.config,self.a,'a'*64,None)
        trust=RequestTrust(self.config,self.state)
        self.assertEqual(trust.authorize(self.a).fingerprint,bytes.fromhex('a'*64))
        self.assertIsNone(trust.policy(self.b))
        with self.assertRaises(ValueError): save_destination(self.config,self.a,'b'*64,None)
        save_destination(self.config,self.a,'forgotten','a'*64)
        self.assertIsNone(trust.policy(self.a))
    def test_legacy_forget(self):
        atomic(self.config/'service.json',{'endpoint':self.a})
        atomic(self.config/'trust.json',{self.a:'a'*64})
        self.assertEqual(records_for(self.config)[self.a],'a'*64)
        save_destination(self.config,self.a,'forgotten','a'*64)
        self.assertIsNone(RequestTrust(self.config,self.state,self.a).policy(self.a))
    def test_observed_only_no_auth(self):
        observe(self.state,self.a); observe(self.state,self.b,changed=True); observe(self.state,self.b)
        entries=read_private(self.state/'observed-destinations.json',{})
        self.assertEqual(set(entries),{self.a,self.b}); self.assertTrue(entries[self.b]['changed'])
        self.assertIsNone(RequestTrust(self.config,self.state).policy(self.a))
        clear_warning(self.state,self.b)
        self.assertFalse(read_private(self.state/'observed-destinations.json',{})[self.b]['changed'])
    def test_firefox_candidates(self):
        root=self.root/'firefox'; profile=root/'p'; profile.mkdir(parents=True)
        (root/'profiles.ini').write_text('[Profile0]\nIsRelative=1\nPath=p\n')
        uuid='a8557567-869d-4770-b361-76cc0b6ebfe0'; origin='moz-extension://'+uuid
        (profile/'prefs.js').write_text('user_pref("extensions.webextensions.uuids", '+json.dumps(json.dumps({EXTENSION:uuid}))+');\n')
        oid='OID.2.16.840.1.101.3.4.2.1'; pin=':'.join(['AA']*32)
        (profile/'cert_override.txt').write_text(f'nas:5001:\t{oid}\t{pin}\t\nother:5001:^userContextId=2\t{oid}\t{pin}\t\nwrong:5001:\tOID.1.2.3\t{pin}\t\n')
        self.assertEqual(candidates(origin,[root]),{self.a:'a'*64}); self.assertEqual(candidates('moz-extension://other',[root]),{})
        self.assertIsNone(RequestTrust(self.config,self.state).policy(self.a))
        with (profile/'cert_override.txt').open('a') as f: f.write(f'nas:5001:\t{oid}\t'+ 'BB'*32+'\t\n')
        self.assertEqual(candidates(origin,[root]),{})
