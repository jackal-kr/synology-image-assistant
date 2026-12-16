# Changelog

This record summarizes the technical milestones leading to the first public release. The beta milestones are development history, not separate public release commitments.

## [1.0.1] — 2026-12-16

Maintenance release following live Ubuntu/GNOME testing of 1.0.0.

### Reliability and desktop maintenance

- Verify tray registration with the StatusNotifierWatcher after startup and registration attempts. Re-register when the watcher changes or the icon is removed, with a lightweight 15-second fallback check and transition-only diagnostics. The media backend does not need to restart when the tray registration is lost.
- Restart a failed tray process using the same bounded systemd policy as the backend (five-second restart delay, at most three starts per 60 seconds). Deliberate Exit remains a clean stop, not an automatic restart. Record unexpected child exits and systemd restart counters in structured diagnostics when observable.
- Close new gateway admission during shutdown, let admitted work/response handlers finish and explicitly close idle WebSocket connections and Socket.IO background tasks. The supervisor now reports successful intentional termination as exit code 0 while preserving real child-process failure status. Active UI Exit still drains the core before stopping the unit.
- Replace legacy GTK file chooser and libadwaita About/message dialogs with `Gtk.FileDialog`, `Adw.AboutDialog` and `Adw.AlertDialog`. Cancelled exports are not failures. Require GTK 4.10+ and libadwaita 1.5+.
- Coalesce routine browser reconnects: the first connection is recorded, overlapping sessions are tracked, and disconnection is recorded only after a 90-second absence. Processing and security errors are still recorded individually. The official extension and its protocol remain unmodified.
- Retain the 5 MiB structured-log budget, manual clearing, all ten languages, existing media-processing, VPN and certificate-validation policies. Add regression coverage for tray recovery, service termination, idle WebSocket cleanup and browser diagnostic coalescing.

## [1.0.0] — 2026-12-16

First public release of the independent Linux companion for Synology Photos.

### Desktop experience

- Native GTK4/libadwaita Settings, a lightweight tray indicator and GNOME application launcher using original community artwork.
- English, Polish, Russian, Ukrainian, German, Spanish, French, Czech, Slovak and Hungarian interface translations, with system-language selection and persistent preferences.
- GNOME launcher starts the background services and opens Settings, using a dedicated activation script and bundled PNG icon. Start-at-login remains background-only.
- Settings hamburger menu with About, Help and Exit; tray menu with Settings, About, Help and Exit. Author credit: JOD.
- Immediate shutdown feedback, duplicate-click protection and safe draining of active processing before service shutdown.

### Media and interoperability

- Automatic discovery and native messaging registration for the official Firefox extension.
- JPEG preview generation, HEIC/HEIF support through installed decoders, and video thumbnail processing.
- Bounded chunk assembly, retained-media handling, H.264 conversion and endpoint-bound delivery state; VAAPI acceleration where available with software fallback.
- Browser-request-driven processing with private-network HTTPS validation and certificate pinning for supported video delivery, including routed private subnets and VPNs with established certificate evidence. Route and trust changes during processing are rejected.
- Persistent bounded structured diagnostics, actual debug log export and confirmed manual clearing, actionable localized security notifications, codec availability checks, private local state and Debian packaging.
- Architecture, browser protocol and security documentation.

## Development milestones

### Beta 9 — local delivery policy

Established the automatic on-link security policy: validate the exact upload contract, directly connected private IPv4 destination, source identity and size, certificate pin and network route. Security failures are reported without disrupting routine previews. Consolidated the architecture and security reference documentation.

### Betas 6–8 — browser-driven video processing

Documented the official extension's message protocol and established browser-supplied destinations and transaction parameters. Integrated certificate verification and per-destination job identity with the retained-media workflow. Refined endpoint isolation, combined preview-and-retention requests, and handling of expired or uncertain delivery transactions.

### Betas 3–5 — desktop integration and interoperability

Established automatic Firefox profile discovery, native host registration and reliable background startup. Refined compact Settings, codec probing, diagnostic export and certificate validation. Verified preview processing using the official extension.

### Betas 1–2 — standalone Linux foundation

Established the Python-native service, desktop tray, private IPC, Debian packaging and systemd user services. Integrated the mature image and video engines, bounded transfer storage, processing lifecycle and delivery ledger into the standalone companion.

[1.0.1]: https://github.com/jackal-kr/synology-image-assistant/releases/tag/v1.0.1
[1.0.0]: https://github.com/jackal-kr/synology-image-assistant/releases/tag/v1.0.0
