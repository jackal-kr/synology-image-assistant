# Application architecture — 1.0.0

The independent Linux companion implements the desktop side of Synology Image Assistant. It is a tray-first background helper, not a NAS client. Synology Photos schedules media work and supplies authorization through the official Firefox extension; the assistant never logs in to DSM or scans the library.

```mermaid
flowchart TD
  P[Synology Photos] <-->|MessagePort| E[Firefox content script and worker]
  E -->|Native messaging discovery| N[native-host/discovery.py]
  E <-->|Socket.IO on localhost 18766| G[core/python_gateway.py]
  G <-->|Private Unix socket| A[core/application.py]
  A --> T[transfer.py: bounded media spool]
  A --> I[media/image_engine.py and video_engine.py]
  A --> D[delivery.py and local_policy.py]
  D -->|Pinned HTTPS multipart upload| P
  D --> L[Private SQLite job ledger]
  G --> Z[diagnostics.py: bounded structured events]
  A --> Z
  D --> Z
  W -->|Sanitized export| Z
  S[desktop/tray.py] -->|Health and local lifecycle| G
  S --> W[desktop/settings.py]
```

## Components and startup

The Debian package installs the Python service and tray under `/usr/share/synology-image-assistant`, user systemd units under `/usr/lib/systemd/user`, a launcher and setup helper in `/usr/bin`, and documentation. No Node/npm. Dependencies include Python Socket.IO/aiohttp, Pillow, libheif tools, FFmpeg/FFprobe, GTK4/libadwaita, iproute2 and OpenSSL. `scripts/setup.py` discovers the official Firefox extension UUID, registers the native messaging host in modern and legacy locations, and starts the backend; the tray starts even if extension setup is incomplete. `scripts/service.py` validates private config and starts `scripts/run.sh`, which supervises the gateway and core processes, creates a private runtime socket/spool and removes them on shutdown. User systemd restarts failed backend instances. Exit uses `lifecycle.py` to drain work and stop both services; start-at-login is configurable. GNOME Settings launcher works without a tray watcher; a compatible StatusNotifier/AppIndicator host is needed only for a visible tray.

## Request lifecycle

1. Photos opens a MessagePort to the official extension. Native messaging returns loopback host, port and protocol. The extension sends `capability` to discover media support, without a NAS URL.
2. The gateway checks exact configured extension Origin, acknowledgement framing, limits and request metadata, then forwards to the core over its private socket. `capabilities.py` probes installed codecs; codec display is a capability check, not exhaustive decode validation.
3. `upload` or `slice_upload` carries bytes. `transfer.py` assembles chunks with opaque identifiers and limits, retaining sources only when requested. The media worker generates the JPEG preview sizes returned to the browser; the browser handles storage. HEIF/HEIC, standard image decoding and video thumbnails are handled by the media engine. Actual support depends on installed decoders. High-resolution HEIF limits and resource controls remain in the media layer.
4. A retained video can be submitted via `video_upload`, which supplies the exact destination and transaction parameters. The core validates the contract and source size. `local_policy.py` classifies the route as directly connected or routed private IPv4, then enforces the corresponding certificate trust requirements before transcoding; `video_engine.py` converts with FFmpeg using VAAPI where supported or software fallback. No NAS address is needed for previews.
5. `delivery.py` records endpoint-bound job identity, source hash, status and hashed transaction ID. It rechecks the authorized route and stored pin and sends the H.264 rendition as multipart HTTPS, without redirects or proxies, using the leaf pin. A confirmed successful NAS API response marks delivery confirmed and removes the rendition. Timeout or ambiguous response is retained as uncertain, never blindly retried. Expired transactions require fresh authorization from the browser.
6. The core returns an acknowledgement. Original media is not replaced by the assistant. Processing state is internal; no dashboard, queue, NAS list or recovery UI.

## State and diagnostics

Configuration lives in `$XDG_CONFIG_HOME/synology-image-assistant` (default `~/.config`); state in `$XDG_STATE_HOME/synology-image-assistant` (default `~/.local/state`); preview spool in `$XDG_CACHE_HOME/synology-image-assistant` (default `~/.cache`). Private files include service configuration, endpoint pins and preferences; SQLite tracks jobs and events. Temporary transfer tokens expire. Durable delivery state protects against replay after crash. Cache limits and cleanup are enforced by the media and transfer layers. Tray status comes from `/health`; security warnings are read from a private state file and rate-limited. General Settings contains language (system default or ten supported languages), start at login, sanitized debug export and confirmed manual clearing; Codecs shows probed availability. The tray exposes Settings, About, Help and Exit; the Settings hamburger menu omits Settings and separates Exit. The GNOME desktop entry invokes `/usr/bin/synology-image-assistant-settings`, which queues the tray service start and invokes `desktop/settings.py` directly using standard single-instance GTK activation. It preserves the compositor activation environment and writes startup diagnostics to the private state directory. `synology-image-assistant --settings` uses the same launcher. Login startup is tray-only. The desktop entry references an absolute path to the bundled 128-pixel PNG; matching PNG and SVG theme assets support other desktop surfaces. UI language is stored separately in private ui.json. Exit shares one tray-owned shutdown path, acknowledges immediately, disables repeated Exit requests, waits for initialization and drains active tasks before stopping the backend. Settings closes when the tray service disappears. The bundled community artwork is used for the tray, launcher and About window.

The shared `diagnostics.py` writer records structured events from the gateway, core, delivery policy and tray. A process-shared file lock protects rotation, clearing and export; five files of up to 1 MiB each are retained under the private state `diagnostics/` directory. Only explicitly allowed fields are persisted, with UTC timestamps. Settings exports those events with actionable fixed guidance, health and codec status; no raw journal or transaction payloads. Clearing uses the same process-shared lock and removes only retained event files; the lock, preferences, trust, and media/delivery state remain intact. New events continue to be recorded. See [Troubleshooting](TROUBLESHOOTING.md).

## References and limits

See [protocol](BROWSER_EXTENSION_PROTOCOL.md) for verified message fields and [security model](SECURITY_MODEL.md) for trust and limitations. Version 1.0.0 deliberately does not support public-IP, hostname or IPv6 uploads or independent NAS downloads. Local integration tests do not establish full live DSM compatibility. Build using `bash scripts/build-deb.sh`; regression tests reside in `tests/`. Normal service authorization uses `LocalRequestTrust` in `local_policy.py`.

## Build and verification

The package build requires Bash, standard file utilities and `dpkg-deb`; PNG and SVG artwork are included in source, so no icon conversion tool is required at installation or build time. The runtime package declares its Python, GTK, FFmpeg, libheif, OpenSSL, systemd and networking dependencies. For source tests, install Python Pillow, aiohttp and Socket.IO, FFmpeg/FFprobe, OpenSSL and libheif tools; run `python3 -m unittest discover -s tests`. The isolated protocol lab uses synthetic media and local test servers, not production credentials. Live desktop testing requires a graphical GTK4/libadwaita session.
