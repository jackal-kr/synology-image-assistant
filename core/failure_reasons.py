# SPDX-License-Identifier: GPL-3.0-or-later
"""Fixed diagnostic vocabulary. Never persist arbitrary exception or URL text."""
REASONS=frozenset({
    'Invalid input size','No video stream','Unsupported dimensions',
    'Dolby Vision preview not validated','Frame extraction failed','Unsupported image format',
    'Image resolution exceeds limit','HEIC metadata unavailable','Large multi-image HEIC unsupported',
    'Insufficient memory for large image','Insufficient temporary disk space',
    'Preview worker timed out','Preview decoder failed','Preview resource limit or decoder failure',
    'Invalid download URL','Download endpoint not approved','Download API not approved',
    'Invalid download flags','NAS download rejected','NAS download failed','Download exceeds spool limit',
    'NAS download authorization refused','NAS download returned non-media response',
    'NAS download timed out','NAS download TLS verification failed',
    'NAS download temporarily unavailable','Incomplete download','Invalid media request','Preview history write failed',
})
def safe_reason(value,default='Invalid media request'):
    return value if isinstance(value,str) and value in REASONS else default


def run_private(coroutine):
    """Suppress raw asynchronous exception contexts, which may contain URLs."""
    import asyncio
    async def guarded():
        asyncio.get_running_loop().set_exception_handler(lambda *_: print('Private network operation failed',flush=True))
        return await coroutine
    return asyncio.run(guarded())

# Guidance is deliberately advisory; the browser owns job scheduling.
def recovery_hint(reason):
    if reason in ('NAS download temporarily unavailable','NAS download timed out','NAS download failed','Incomplete download'):
        return 'Check NAS connectivity; request regeneration in Synology Photos'
    if reason == 'NAS download authorization refused':
        return 'Reopen Synology Photos for fresh authorization'
    if reason == 'NAS download TLS verification failed':
        return 'Verify NAS certificate before retrying'
    if reason in ('Insufficient memory for large image','Insufficient temporary disk space','Download exceeds spool limit'):
        return 'Free resources before requesting regeneration'
    if reason in ('Image resolution exceeds limit','Unsupported image format','Large multi-image HEIC unsupported'):
        return 'Format or resolution not supported; do not retry unchanged'
    return 'Inspect the source; request regeneration in Synology Photos if appropriate'
