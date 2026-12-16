"""Read only Firefox's registered extension UUID; never modify a profile."""
import configparser
import json
import os
import re
from pathlib import Path

EXTENSION = 'synofoto-extension@synology.com'
ORIGIN_PATTERN = r'moz-extension://[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}'
PREF = re.compile(r'^\s*user_pref\("extensions\.webextensions\.uuids",\s*("(?:[^"\\]|\\.)*")\);\s*$', re.M)


def profile_roots():
    home = Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
    return [config / "mozilla/firefox", home / ".mozilla/firefox",
            home / "snap/firefox/common/.mozilla/firefox",
            home / ".var/app/org.mozilla.firefox/.mozilla/firefox",
            home / ".var/app/org.mozilla.firefox/config/mozilla/firefox"]

def origins(profile_root=None):
    roots = [Path(profile_root)] if profile_root is not None else profile_roots()
    return sorted({origin for root in roots for origin in _origins(root)})

def _origins(root):
    profiles = configparser.ConfigParser(interpolation=None)
    try:
        profiles.read(root / 'profiles.ini', encoding='utf-8')
    except (OSError, ValueError, configparser.Error):
        return []
    found = set()
    for section in profiles.sections():
        if not section.startswith('Profile'):
            continue
        try:
            path = Path(profiles[section]['Path'])
            if profiles[section].getboolean('IsRelative', fallback=True):
                path = root / path
            prefs = path / 'prefs.js'
            if not prefs.is_file() or prefs.stat().st_size > 16 * 1024 * 1024:
                continue
            matches = PREF.findall(prefs.read_text(encoding='utf-8'))
            if len(matches) != 1:
                continue
            value = json.loads(json.loads(matches[0])).get(EXTENSION)
            candidate = 'moz-extension://' + value if isinstance(value, str) else ''
            if re.fullmatch(ORIGIN_PATTERN, candidate):
                found.add(candidate.lower())
        except (OSError, ValueError, TypeError, AttributeError, KeyError, configparser.Error):
            continue
    return sorted(found)
