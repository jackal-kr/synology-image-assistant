# SPDX-License-Identifier: GPL-3.0-or-later
"""Private IPv4 delivery. On-link TOFU; routed destinations require existing trust."""
import ipaddress, json, ssl, subprocess, time
from urllib.parse import urlsplit
from request_trust import RequestTrust, endpoint_for, records_for, save_destination, atomic
from certificate_info import inspect_certificate
from diagnostics import event

PRIVATE=tuple(ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
MESSAGES={
 'invalid_destination':'Invalid NAS destination. Open Synology Photos using its HTTPS private IPv4 address.',
 'private_address_required':'Video delivery requires a private IPv4 NAS address. Check the Photos URL.',
 'route_unavailable':'No usable NAS route. Check the local network or VPN connection.',
 'route_invalid':'Invalid NAS network route. Check the local network or VPN connection.',
 'route_changed':'NAS route changed. Reconnect the network or VPN and regenerate the preview.',
 'trust_revoked':'NAS trust was revoked. Review the saved certificate before retrying.',
 'certificate_changed':'NAS certificate changed. Verify the certificate and review the saved pin before retrying.',
 'certificate_expired':'NAS certificate expired. Renew the certificate before retrying.',
 'certificate_not_yet_valid':'NAS certificate is not yet valid. Check the system clock and NAS certificate.',
 'firefox_mismatch':'NAS certificate does not match Firefox trust. Verify the certificate in Firefox before retrying.',
 'certificate_untrusted_routed':'Routed NAS requires verified TLS, a saved pin or a matching Firefox certificate exception. Verify NAS identity before retrying.',
 'certificate_inspection_failed':'Cannot verify NAS certificate. Check HTTPS connectivity and the certificate.',
 'trust_store_failed':'Cannot read or save NAS trust. Check private configuration permissions.',
 'invalid_upload':'Invalid Synology video upload request. Update or reopen Synology Photos and retry.',
 'invalid_media':'Invalid retained video. Request a fresh preview in Synology Photos.',
 'redirect_refused':'NAS redirected the video upload. Check the Photos HTTPS address.',
 'upload_certificate_failed':'NAS certificate verification failed during upload. Verify the certificate before retrying.',
}
class PolicyError(ValueError):
    def __init__(self,reason): self.reason=reason; super().__init__(MESSAGES[reason])

def route_info(endpoint):
    try: host=urlsplit(endpoint_for(endpoint)).hostname
    except (ValueError,TypeError): raise PolicyError('invalid_destination') from None
    try: address=ipaddress.IPv4Address(host)
    except ValueError: raise PolicyError('private_address_required') from None
    if not any(address in n for n in PRIVATE): raise PolicyError('private_address_required')
    def ip(*args):
        return json.loads(subprocess.check_output(['/usr/sbin/ip','-j',*args],timeout=3))
    try: routes=ip('route','get',str(address))
    except (OSError,ValueError,subprocess.SubprocessError): raise PolicyError('route_unavailable') from None
    if not isinstance(routes,list) or len(routes)!=1 or not isinstance(routes[0],dict): raise PolicyError('route_unavailable')
    route=routes[0]; dev=route.get('dev')
    if not isinstance(dev,str) or not dev or dev=='lo' or route.get('type','unicast')!='unicast': raise PolicyError('route_invalid')
    try:
        links=ip('addr','show','dev',dev)
        if not isinstance(links,list) or not links: raise PolicyError('route_unavailable')
        direct=False
        for link in links:
            for info in link.get('addr_info',[]):
                if info.get('family')!='inet': continue
                iface=ipaddress.ip_interface(f"{info['local']}/{info['prefixlen']}")
                if address==iface.ip: raise PolicyError('route_invalid')
                network=iface.network
                if link.get('link_type')=='ether' and info.get('scope')=='global' and address in network:
                    if network.prefixlen<31 and address in (network.network_address,network.broadcast_address): raise PolicyError('route_invalid')
                    if not route.get('gateway'): direct=True
    except PolicyError: raise
    except (OSError,ValueError,TypeError,KeyError,AttributeError,subprocess.SubprocessError): raise PolicyError('route_unavailable') from None
    result={'destination':str(address),'route':'direct' if direct else 'routed','interface':dev}
    if route.get('gateway'): result['gateway']=route['gateway']
    if route.get('prefsrc'): result['source']=route['prefsrc']
    event('security_route',**result)
    return result

def local_address(endpoint):
    """Compatibility helper: validates a usable private route, not certificate trust."""
    return ipaddress.IPv4Address(route_info(endpoint)['destination'])

class LocalRequestTrust(RequestTrust):
    def warn(self, message):
        # Legacy fixed call sites; never persist arbitrary exception text.
        known={'Video delivery blocked: invalid Synology upload request.':'invalid_upload','Video delivery blocked: invalid retained media.':'invalid_media','Video delivery blocked: redirect refused.':'redirect_refused','Video delivery blocked: NAS certificate verification failed.':'upload_certificate_failed','Video delivery blocked: local route changed.':'route_changed'}
        reason=known.get(message,'invalid_destination'); self.warn_reason(reason)
    def warn_reason(self,reason,**fields):
        message=MESSAGES[reason]
        event('security_blocked',reason=reason,**fields)
        try: atomic(self.state/'security-warning.json',{'message':message,'reason':reason,'at':time.time()})
        except (OSError,ValueError): pass
        print('Security: '+message,flush=True)
    def authorize(self,endpoint,timeout=75):
        import aiohttp
        self.authorized_route=None
        fields={}
        try:
            try:
                endpoint=endpoint_for(endpoint)
            except (ValueError,TypeError): raise PolicyError('invalid_destination') from None
            fields={'destination':urlsplit(endpoint).hostname,'port':urlsplit(endpoint).port or 443}
            route=route_info(endpoint)
            fields={'destination':route['destination'],'port':urlsplit(endpoint).port or 443,'route':route['route']}
            with self.lock:
                try: prior=records_for(self.config).get(endpoint)
                except (ValueError,OSError,TypeError,AttributeError): raise PolicyError('trust_store_failed') from None
                if prior=='forgotten': raise PolicyError('trust_revoked')
                if prior and prior!='system':
                    try: data=inspect_certificate(endpoint,expected_pin=prior)
                    except ValueError as exc:
                        if str(exc)=='Configured certificate pin does not match': raise PolicyError('certificate_changed') from None
                        raise
                    verification='stored_pin'
                else:
                    try:
                        data=inspect_certificate(endpoint); verification='system_ca'
                    except ssl.SSLCertVerificationError:
                        if prior=='system': raise PolicyError('certificate_changed') from None
                        data=inspect_certificate(endpoint,discovery=True); verification='local_first_use'
                if data['status']=='Expired': raise PolicyError('certificate_expired')
                if data['status']=='Not yet valid': raise PolicyError('certificate_not_yet_valid')
                actual=data['fingerprint']
                if prior is None:
                    from firefox_trust import candidates
                    from request_trust import read_private
                    origin=read_private(self.config/'service.json',{}).get('origin')
                    hint=candidates(origin).get(endpoint)
                    if hint and hint!=actual: raise PolicyError('firefox_mismatch')
                    if hint: verification='firefox_exception'
                    if route['route']=='routed' and verification=='local_first_use': raise PolicyError('certificate_untrusted_routed')
                if prior in (None,'system'):
                    # Do not persist a newly observed pin if the route changed during inspection.
                    if route_info(endpoint)!=route: raise PolicyError('route_changed')
                    try: save_destination(self.config,endpoint,actual,prior)
                    except (OSError,ValueError,TypeError): raise PolicyError('trust_store_failed') from None
                event('security_certificate',verification=verification,success=True,**fields)
                tls=aiohttp.Fingerprint(bytes.fromhex(actual))
                self.authorized_route=(endpoint,route,tls.fingerprint)
                return tls
        except PolicyError as exc:
            self.warn_reason(exc.reason,**fields); raise
        except (ValueError,OSError,subprocess.SubprocessError,ssl.SSLError,KeyError,TypeError,AttributeError):
            self.warn_reason('certificate_inspection_failed',**fields)
            raise PolicyError('certificate_inspection_failed') from None

    def recheck(self,endpoint,tls):
        """Block route changes during conversion; the new request may authorize afresh."""
        fields={}
        try:
            endpoint=endpoint_for(endpoint)
            fields={'destination':urlsplit(endpoint).hostname,'port':urlsplit(endpoint).port or 443}
            route=route_info(endpoint)
            fields['route']=route['route']
            if getattr(self,'authorized_route',None)!=(endpoint,route,getattr(tls,'fingerprint',None)):
                raise PolicyError('route_changed')
            prior=records_for(self.config).get(endpoint)
            if prior=='forgotten': raise PolicyError('trust_revoked')
            if prior != tls.fingerprint.hex(): raise PolicyError('certificate_changed')
        except PolicyError as exc:
            self.warn_reason(exc.reason,**fields); raise
        except (ValueError,OSError,TypeError,AttributeError):
            self.warn_reason('trust_store_failed',**fields); raise PolicyError('trust_store_failed') from None
