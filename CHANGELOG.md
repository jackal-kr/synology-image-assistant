# Changelog

This record summarizes the technical milestones leading to the first public release. The beta milestones are development history, not separate public release commitments.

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

[1.0.0]: https://github.com/jackal-kr/synology-image-assistant/releases/tag/v1.0.0
