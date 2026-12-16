import sys, unittest, ssl
from pathlib import Path
from unittest.mock import patch, MagicMock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'core'))
from certificate_info import endpoint_from_host, inspect_certificate
from trust import endpoint_check
class CertificateSetupTests(unittest.TestCase):
    def test_hostname(self):
        self.assertEqual(endpoint_from_host('nas.local'),'https://nas.local:5001/webapi/entry.cgi')
        self.assertEqual(endpoint_from_host('192.168.1.7:8443'),'https://192.168.1.7:8443/webapi/entry.cgi')
        self.assertEqual(endpoint_from_host('[::1]'),'https://[::1]:5001/webapi/entry.cgi')
    def test_invalid(self):
        for host in ('user@nas','nas/path','nas:0','nas:65536','nas\\evil','nas?foo','nas:bad'):
            with self.subTest(host=host), self.assertRaises(ValueError): endpoint_from_host(host)
        for endpoint in ('https://nas:0/webapi/entry.cgi','https://nas:65536/webapi/entry.cgi','https://nas\\evil/webapi/entry.cgi'):
            with self.assertRaises(ValueError): endpoint_check(endpoint)
    def test_discovery_no_automatic_trust(self):
        import hashlib
        with patch('certificate_info.socket.create_connection') as connect, patch('certificate_info.ssl.create_default_context') as context, patch('certificate_info.subprocess.run') as run:
            tls=context.return_value.wrap_socket.return_value.__enter__.return_value
            tls.getpeercert.return_value=b'certificate'
            run.return_value.stdout=b'notBefore=Jan  1 00:00:00 2020 GMT\nnotAfter=Dec 31 00:00:00 2030 GMT\n'
            result=inspect_certificate('https://nas:5001/webapi/entry.cgi',discovery=True)
            self.assertEqual(result['verification'],'unverified discovery')
            self.assertEqual(result['fingerprint'],hashlib.sha256(b'certificate').hexdigest())
            self.assertEqual(context.return_value.verify_mode,ssl.CERT_NONE)
            tls.sendall.assert_not_called()
            with self.assertRaises(ValueError): inspect_certificate('https://nas:5001/webapi/entry.cgi','ab'*32)
