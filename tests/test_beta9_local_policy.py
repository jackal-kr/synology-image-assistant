import json, sys, tempfile, unittest, ssl, subprocess
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'core'))
from local_policy import LocalRequestTrust, local_address, route_info, PolicyError
from request_trust import records_for, atomic
EP='https://192.168.1.7:5001/webapi/entry.cgi'
PIN='a'*64
DATA={'fingerprint':PIN,'status':'Valid'}
DIRECT={'destination':'192.168.1.7','route':'direct','interface':'eth0'}
VPN={'destination':'192.168.1.7','route':'routed','interface':'tun0','gateway':'10.16.0.1','source':'10.16.0.2'}
class LocalPolicyTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.root=Path(t.name); self.policy=LocalRequestTrust(self.root/'config',self.root/'state')
    def test_address_rules(self):
        for host in ('127.0.0.1','8.8.8.8','169.254.1.1','nas.local','[::1]','100.64.0.1'):
            with patch('local_policy.subprocess.check_output') as ip:
                with self.assertRaises(PolicyError): local_address(f'https://{host}/webapi/entry.cgi')
                ip.assert_not_called()
    def test_route_rules(self):
        route=[{'dev':'eth0'}]; link=[{'link_type':'ether','addr_info':[{'family':'inet','scope':'global','local':'192.168.1.2','prefixlen':24}]}]
        with patch('local_policy.subprocess.check_output',side_effect=[json.dumps(route),json.dumps(link)]): self.assertEqual(route_info(EP),DIRECT)
        route[0]['gateway']='192.168.1.1'
        with patch('local_policy.subprocess.check_output',side_effect=[json.dumps(route),json.dumps(link)]): self.assertEqual(route_info(EP)['route'],'routed')
        for bad in ([{'dev':'lo','type':'local'}],[{'dev':'eth0','type':'blackhole'}],[],[{'type':'unreachable'}]):
            with patch('local_policy.subprocess.check_output',return_value=json.dumps(bad)):
                with self.assertRaises(PolicyError): local_address(EP)
        link[0]['addr_info'][0]['prefixlen']=30; route[0].pop('gateway')
        with patch('local_policy.subprocess.check_output',side_effect=[json.dumps(route),json.dumps(link)]):
            self.assertEqual(route_info(EP)['route'],'routed')
        with patch('local_policy.subprocess.check_output',side_effect=subprocess.TimeoutExpired('ip',3)):
            with self.assertRaisesRegex(PolicyError,'No usable NAS route'): route_info(EP)
    def test_exact_vpn_route_and_matching_firefox_exception(self):
        route=[{'dst':'192.168.1.7','dev':'tun0','gateway':'10.16.0.1','prefsrc':'10.16.0.2','uid':1000}]
        link=[{'link_type':'none','addr_info':[{'family':'inet','scope':'global','local':'10.16.0.2','prefixlen':24}]}]
        with patch('local_policy.subprocess.check_output',side_effect=[json.dumps(route),json.dumps(link)]*3),patch('local_policy.inspect_certificate',side_effect=[ssl.SSLCertVerificationError(),DATA]),patch('firefox_trust.candidates',return_value={EP:PIN}):
            tls=self.policy.authorize(EP); self.assertEqual(tls.fingerprint,bytes.fromhex(PIN)); self.policy.recheck(EP,tls)
        self.assertEqual(records_for(self.root/'config')[EP],PIN)
    def test_first_use_pin_and_change(self):
        with patch('local_policy.route_info',return_value=DIRECT),patch('local_policy.inspect_certificate',side_effect=[ssl.SSLCertVerificationError(),DATA]),patch('firefox_trust.candidates',return_value={}):
            self.assertEqual(self.policy.authorize(EP).fingerprint,bytes.fromhex(PIN))
        self.assertEqual(records_for(self.root/'config')[EP],PIN)
        with patch('local_policy.route_info',return_value=VPN),patch('local_policy.inspect_certificate',side_effect=ValueError('Configured certificate pin does not match')):
            with self.assertRaisesRegex(PolicyError,'certificate changed'): self.policy.authorize(EP)
        self.assertEqual(records_for(self.root/'config')[EP],PIN)
        self.assertEqual(json.loads((self.root/'state/security-warning.json').read_text())['reason'],'certificate_changed')
    def test_firefox_mismatch_rejected(self):
        with patch('local_policy.route_info',return_value=VPN),patch('local_policy.inspect_certificate',return_value=DATA),patch('firefox_trust.candidates',return_value={EP:'b'*64}):
            with self.assertRaisesRegex(PolicyError,'does not match Firefox'): self.policy.authorize(EP)
        self.assertEqual(records_for(self.root/'config'),{})
    def test_expired_rejected(self):
        for status in ('Expired','Not yet valid'):
            with patch('local_policy.route_info',return_value=VPN),patch('local_policy.inspect_certificate',return_value={'fingerprint':PIN,'status':status}):
                with self.assertRaises(PolicyError): self.policy.authorize(EP)
            self.assertEqual(records_for(self.root/'config'),{})
    def test_routed_unknown_certificate_rejected(self):
        with patch('local_policy.route_info',return_value=VPN),patch('local_policy.inspect_certificate',side_effect=[ssl.SSLCertVerificationError(),DATA]),patch('firefox_trust.candidates',return_value={}):
            with self.assertRaisesRegex(PolicyError,'Routed NAS requires'): self.policy.authorize(EP)
        self.assertEqual(records_for(self.root/'config'),{})
    def test_routed_system_ca(self):
        with patch('local_policy.route_info',return_value=VPN),patch('local_policy.inspect_certificate',return_value=DATA),patch('firefox_trust.candidates',return_value={}):
            self.assertEqual(self.policy.authorize(EP).fingerprint,bytes.fromhex(PIN))
    def test_routed_saved_pin(self):
        atomic(self.root/'config/destinations.json',{EP:PIN})
        with patch('local_policy.route_info',return_value=VPN),patch('local_policy.inspect_certificate',return_value=DATA) as inspect:
            self.assertEqual(self.policy.authorize(EP).fingerprint,bytes.fromhex(PIN))
            inspect.assert_called_once_with(EP,expected_pin=PIN)
    def test_route_change_during_conversion(self):
        with patch('local_policy.route_info',side_effect=[DIRECT,DIRECT,VPN]),patch('local_policy.inspect_certificate',return_value=DATA),patch('firefox_trust.candidates',return_value={}):
            tls=self.policy.authorize(EP)
            with self.assertRaisesRegex(PolicyError,'route changed'): self.policy.recheck(EP,tls)
    def test_revoked_after_conversion(self):
        with patch('local_policy.route_info',return_value=VPN),patch('local_policy.inspect_certificate',return_value=DATA),patch('firefox_trust.candidates',return_value={}):
            tls=self.policy.authorize(EP); atomic(self.root/'config/destinations.json',{EP:'forgotten'})
            with self.assertRaisesRegex(PolicyError,'revoked'): self.policy.recheck(EP,tls)
    def test_route_change_during_first_use_does_not_save_pin(self):
        with patch('local_policy.route_info',side_effect=[DIRECT,VPN]),patch('local_policy.inspect_certificate',return_value=DATA),patch('firefox_trust.candidates',return_value={}):
            with self.assertRaisesRegex(PolicyError,'route changed'): self.policy.authorize(EP)
        self.assertEqual(records_for(self.root/'config'),{})
