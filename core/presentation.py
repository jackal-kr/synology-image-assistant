# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared, read-only presentation rules for GTK and the tray."""
import time
from failure_reasons import recovery_hint, safe_reason
from datetime import datetime

def connection_status(health, now=None):
    if not health: return 'Service unavailable'
    if health.get('admission',{}).get('paused'): return 'Draining active requests' if health['admission']['active'] else 'Processing paused'
    if health.get('active_requests',0): return 'Processing requests'
    last=health.get('last_capability_ms')
    if last is not None and 0 <= (time.time() if now is None else now)-last/1000 <= 75:
        return 'Synology recently connected'
    return 'Waiting for browser'

def history_rows(data):
    rows=[]
    for r in data['jobs']:
        name=r.get('filename') or f"NAS unit {r['unit']} (filename unavailable)"
        detail=f"{r['status']} · {(r.get('output_bytes') or 0)/1048576:.1f} MiB · {r.get('encoder') or '—'}"
        rows.append((r.get('updated') or 0,name,detail))
    for r in data.get('previews',[]):
        rows.append((r['at'],r['filename'] or r['format']+' preview (filename unavailable)',f"Preview generated · {r['seconds']:.2f} s · NAS not verified"))
    for r in data.get("failures",[]):
        reason=safe_reason(r["reason"])
        rows.append((r["at"],r["filename"] or "Media (filename unavailable)","Failed · "+reason+" · "+recovery_hint(reason)))
    return sorted(rows,key=lambda r:r[0],reverse=True)[:500]

def date_label(timestamp):
    return datetime.fromtimestamp(timestamp).strftime('%Y-%m-%d %H:%M:%S') if timestamp else 'Date unavailable'


def filtered_history(data, kind='All', query=''):
    """Filter the existing history model without creating a second ledger."""
    jobs = data.get('jobs', []) if kind in ('All', 'Videos') else []
    if kind == 'Failed': jobs=[r for r in data.get('jobs',[]) if r.get('status') in ('conversion_failed','missing')]
    previews = [r for r in data.get('previews', []) if kind == 'All' or kind == r['format'] or (kind == 'Other' and r['format'] not in ('JPEG', 'HEIF', 'VIDEO'))]
    query = query.strip().casefold()
    return [r for r in history_rows({'jobs': jobs, 'previews': previews, 'failures': data.get('failures',[]) if kind in ('All','Failed') else []}) if not query or query in r[1].casefold() or query in r[2].casefold()]
