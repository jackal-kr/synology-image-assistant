"""TLS certificate inspection only. Discovery sends no HTTP request or credentials."""
import hashlib
import socket
import ssl
import subprocess
import time
from urllib.parse import urlsplit

from trust import endpoint_check, fingerprint


def endpoint_from_host(host):
    host = host.strip()
    if not host or any(c in host for c in '/?#@\\') or any(ord(c) < 33 or ord(c) == 127 for c in host):
        raise ValueError('Enter a hostname or IP address, optionally with a port')
    parsed = urlsplit('https://' + host)
    port = parsed.port if parsed.port is not None else 5001
    if not 1 <= port <= 65535 or not parsed.hostname:
        raise ValueError('Invalid host or port')
    name = parsed.hostname
    if ':' in name:
        name = '[' + name + ']'
    return endpoint_check(f'https://{name}:{port}/webapi/entry.cgi')


def expiry_status(not_after, now=None):
    seconds = ssl.cert_time_to_seconds(not_after) - (time.time() if now is None else now)
    if seconds <= 0:
        return 'Expired'
    if seconds <= 30 * 86400:
        return 'Expires within 30 days'
    return 'Valid expiry date (more than 30 days remaining)'


def inspect_certificate(endpoint, expected_pin=None, *, discovery=False):
    """Use CA validation by default; pin or discovery explicitly permits inspection.

    Never send HTTP data. Discovery must not be used as evidence of authenticity.
    """
    parsed = urlsplit(endpoint_check(endpoint))
    expected = fingerprint(expected_pin) if expected_pin else None
    context = ssl.create_default_context()
    if discovery or expected:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    with socket.create_connection((parsed.hostname, parsed.port or 443), timeout=10) as raw:
        with context.wrap_socket(raw, server_hostname=parsed.hostname) as tls:
            der = tls.getpeercert(binary_form=True)
    if not der:
        raise ValueError('Server did not provide a certificate')
    actual = hashlib.sha256(der).hexdigest()
    if expected and actual != expected:
        raise ValueError('Configured certificate pin does not match')
    result = subprocess.run(['openssl', 'x509', '-inform', 'DER', '-noout', '-startdate', '-enddate'],
                            input=der, capture_output=True, check=True, timeout=5)
    dates = dict(line.split('=',1) for line in result.stdout.decode('ascii').splitlines())
    expiry = dates['notAfter']
    status = 'Not yet valid' if ssl.cert_time_to_seconds(dates['notBefore']) > time.time() else expiry_status(expiry)
    return {'fingerprint': actual, 'expires': expiry, 'status': status,
            'verification': 'pin matched' if expected else 'unverified discovery' if discovery else 'CA verified'}
