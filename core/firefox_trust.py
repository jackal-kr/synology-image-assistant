# SPDX-License-Identifier: GPL-3.0-or-later
"""Read only permanent, default-context Firefox certificate exceptions.
These are candidates, not evidence of an active Photos tab or upload authorization.
"""
import configparser, json, re
from browser_discovery import profile_roots, PREF, EXTENSION
from request_trust import endpoint_for
from trust import fingerprint


def candidates(origin, roots=None):
    found = {}
    if not origin: return found
    for root in roots if roots is not None else profile_roots():
        ini = configparser.ConfigParser(interpolation=None)
        try: ini.read(root/'profiles.ini', encoding='utf-8')
        except (OSError, ValueError, configparser.Error): continue
        for section in ini.sections():
            if not section.startswith('Profile'): continue
            try:
                from pathlib import Path
                path = Path(ini[section]['Path'])
                if ini[section].getboolean('IsRelative', fallback=True): path = root/path
                prefs = path/'prefs.js'; overrides = path/'cert_override.txt'
                if prefs.stat().st_size>16*1024**2 or overrides.stat().st_size>1024**2: continue
                matches=PREF.findall(prefs.read_text(encoding='utf-8'))
                if len(matches)!=1 or 'moz-extension://'+json.loads(json.loads(matches[0])).get(EXTENSION,'') != origin: continue
                for line in overrides.read_text(encoding='utf-8').splitlines():
                    if line.startswith('#'): continue
                    fields=line.split('\t')
                    if len(fields)<3 or fields[1]!='OID.2.16.840.1.101.3.4.2.1': continue
                    # Firefox writes host:port:originAttributes; accept only empty/default attributes.
                    m=re.fullmatch(r'(\[[0-9a-fA-F:]+\]|[A-Za-z0-9.-]+):([0-9]{1,5}):?',fields[0])
                    if not m: continue
                    try:
                        ep=endpoint_for(f'https://{m[1]}:{m[2]}/webapi/entry.cgi')
                        found.setdefault(ep,set()).add(fingerprint(fields[2]))
                    except ValueError: continue
            except (OSError, ValueError, TypeError, KeyError, AttributeError, configparser.Error): continue
    return {ep:next(iter(pins)) for ep,pins in sorted(found.items()) if len(pins)==1}
