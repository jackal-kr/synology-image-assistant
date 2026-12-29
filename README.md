# Synology Image Assistant for Linux

**Version 1.0.1 · By JOD · GPL-3.0-or-later**

An unofficial, native Linux companion for Synology Photos and its official Firefox browser extension. It runs quietly in the background, generates media previews and handles supported video conversions on your computer. Synology Photos remains in charge of the library and processing requests.

[Download v1.0.1](https://github.com/jackal-kr/synology-image-assistant/releases/tag/v1.0.1) · [All releases](https://github.com/jackal-kr/synology-image-assistant/releases) · [Report an issue](https://github.com/jackal-kr/synology-image-assistant/issues)

## Why this project exists

Synology Photos uses a desktop Image Assistant together with a browser extension to generate compatible previews for modern photo and video formats. Synology provides desktop assistants for Windows and macOS, but Linux users need an equivalent way to participate in this workflow.

The project began with a practical problem: using Synology Photos on Linux with a Synology DS1621+, a NAS without integrated graphics. A desktop computer can take on supported preview and video conversion work when Photos requests it, without turning the NAS into a dedicated transcoding server or requiring another photo-management application.

Earlier work in [synology-image-assistant-linux](https://github.com/jackal-kr/synology-image-assistant-linux) established the media-processing foundation and explored interoperability with Synology Photos. This standalone successor consolidates that experience into a small, Python-native desktop helper. The design is guided by the straightforward desktop experience of the official assistant: install it, open Synology Photos and let it work in the background. Version 1.0 adds native GNOME integration, automatic Firefox discovery, bounded diagnostics and a private-network delivery policy that also supports VPN access with established certificate trust.

The assistant works with the unmodified official Firefox extension. It responds to Photos requests for newly uploaded media and existing items, including manual Generate preview requests. Photos remains responsible for scheduling, library management and persistence. The assistant does not replace Synology Photos or directly alter original media or the NAS database.

This repository is the maintained standalone implementation. The predecessor's installation instructions do not apply here. See [the development history](CHANGELOG.md) for milestones leading to this release.

## Features

- Browser-driven image previews, including HEIC/HEIF where supported by installed decoders, and video thumbnails.
- Chunked video transfer, H.264 conversion with available VAAPI acceleration or software fallback, and validated HTTPS delivery to a private IPv4 NAS, including routed home networks and VPNs when certificate trust is established.
- Native GTK4/libadwaita Settings and a lightweight system tray. No separate NAS account or NAS address configuration is needed.
- Ten interface languages: English, Polish, Russian, Ukrainian, German, Spanish, French, Czech, Slovak and Hungarian, plus automatic system-language selection.
- Automatic Firefox integration, optional start at login, codec availability checks, persistent rotating diagnostic logs, sanitized debug export and manual log clearing.
- Controlled shutdown that finishes active work before stopping the background services; self-healing tray registration and bounded recovery from service failures.

## Install on Ubuntu

Requires GTK 4.10 or newer and libadwaita 1.5 or newer (the Debian package declares these minimum versions).

1. Install the official Synology Image Assistant extension for Firefox.
2. Download `synology-image-assistant_1.0.1_all.deb` from [Releases](https://github.com/jackal-kr/synology-image-assistant/releases).
3. Install the package:

   ```sh
   sudo apt install ./synology-image-assistant_1.0.1_all.deb
   ```

4. Open **Synology Image Assistant** from the GNOME application menu. This starts the background services and opens Settings. Close Settings to keep processing in the background.
5. Open Synology Photos in Firefox and use its normal upload or Generate preview workflow.

A single recognized Firefox extension profile is configured automatically. If discovery is ambiguous, advanced setup accepts `synology-image-assistant-setup --origin moz-extension://UUID`. Modern XDG, legacy, Snap and Flatpak profile registries are searched; discovery does not guarantee every sandboxed browser configuration is compatible. AppIndicator/StatusNotifier support is optional and is needed only for a visible tray icon. The GNOME application menu works independently of the visible tray.

## Everyday use

General Settings contains language, start at login, debug export and log clearing. Codecs reports installed decoder availability (not an exhaustive decode test). The hamburger menu provides About, Help and Exit; the tray also provides Settings. Clicking the tray icon displays readiness. Exit immediately acknowledges shutdown, stops admitting new work and drains active tasks before stopping; an active conversion or upload can delay completion. Idle WebSocket sessions are explicitly closed during shutdown. The tray checks its registration automatically and restores it if the desktop watcher loses it. Unexpected service failures are eligible for bounded systemd restart; intentional Exit is not. Closing the Settings window does not stop the service.

The terminal equivalents are `synology-image-assistant --settings` (start and open Settings) and `synology-image-assistant` (background/tray only). If a desktop shell has cached an old icon or launcher after installation, log out and back in. The dedicated launcher writes startup diagnostics to `$XDG_STATE_HOME/synology-image-assistant/launcher.log` (default `~/.local/state/synology-image-assistant/launcher.log`).

## Troubleshooting

Use **Settings → Export debug logs** to save health, codec information and the recent persistent diagnostic events. The report includes specific route, certificate, processing and delivery results with guidance for security failures, as well as service recovery and tray registration events. Routine browser reconnections within 90 seconds are coalesced rather than filling the log. It does not include raw journal output, transaction credentials, original filenames or media. It can contain private IP addresses and interface names; review it before sharing. See [Troubleshooting](docs/TROUBLESHOOTING.md) for VPN and certificate checks.

**Settings → Clear debug logs** removes the current and rotated diagnostic event files after confirmation. New events continue to be recorded immediately; no restart is required. Automatic rotation retains at most five event files of 1 MiB each (approximately 5 MiB total). Clearing does not affect preferences, certificate trust, media, delivery state, earlier exported reports or separate system/launcher logs. Export first if you need to preserve the history.

## Supported scope and security

Video delivery is limited to HTTPS literal RFC1918 IPv4 addresses and the validated Synology Photos Shared Space converted-file API. Direct local subnets, routed private subnets, VLANs and VPN connections are supported by the route policy. On a directly connected subnet, an unknown private certificate may be pinned on first use; routed connections require a matching existing pin, a matching permanent Firefox certificate exception for the configured profile and endpoint, or successful system TLS validation. A changed certificate, unverified routed destination or route change during processing blocks delivery. Public IP, hostname and IPv6 destinations are outside the 1.0 scope. Browser-supplied previews do not require a direct NAS connection. The extension does not forward the originating webpage URL, so this policy cannot authenticate the originating tab. Read the [security model](docs/SECURITY_MODEL.md) before deploying.

The project has been tested on Ubuntu/GNOME with Firefox and Synology Photos. The maintainer confirmed normal preview operation, desktop integration, VPN delivery and debug export on the 1.0 baseline. Live journal evidence from 1.0.0 confirmed VAAPI conversion followed by a Synology API-acknowledged video upload. Version 1.0.1 contains lifecycle and desktop corrections, with mocked watcher and local transport regression coverage. Live GNOME recovery, modern dialog behavior and a repeat of full DSM video delivery remain acceptance tests for this maintenance release. Other distributions, browsers and network configurations are not claimed as supported. This is not an independently audited security product.

## Development and documentation

Build a Debian package with `bash scripts/build-deb.sh`. Run the regression suite with `PYTHONPATH=core:scripts python3 -m unittest discover -s tests`. Build and test dependencies are listed in the [architecture document](docs/ARCHITECTURE.md). No Node.js or npm is needed.

- [Architecture and processing lifecycle](docs/ARCHITECTURE.md)
- [Browser extension protocol](docs/BROWSER_EXTENSION_PROTOCOL.md)
- [Security model and limitations](docs/SECURITY_MODEL.md)
- [Troubleshooting and diagnostic export](docs/TROUBLESHOOTING.md)
- [Security reporting](SECURITY.md)
- [Development history](CHANGELOG.md)

## Uninstall

Run `synology-image-assistant-setup --remove` as your desktop user, then `sudo apt purge synology-image-assistant`. Private configuration and state are retained.

## Official Synology resources

- [Synology Photos](https://www.synology.com/en-us/dsm/feature/photos)
- [Image Assistant specifications](https://www.synology.com/en-us/dsm/7.2/software_spec/image_assistant)
- [Image Assistant quick start](https://kb.synology.com/en-af/DSM/tutorial/Quick_Start_Synology_Image_Assistant)
- [Frequently asked questions](https://kb.synology.com/en-global/DSM/tutorial/Frequently_asked_questions_about_Synology_Image_Assistant)

Install the official browser extension separately from Synology's recommended channel; it is not bundled or modified here.

## License and affiliation

Distributed under GPL-3.0-or-later; see [LICENSE](LICENSE). The project uses its own bundled artwork and does not distribute Synology software or proprietary artwork. Synology and Synology Photos are trademarks of their respective owner. This project is independent and is not affiliated with or endorsed by Synology.

## VS Code development tasks

Open the repository folder in VS Code. Use **Terminal → Run Task** (or `Ctrl+Shift+P`, then `Tasks: Run Task`). Three tasks are provided in `.vscode/tasks.json`:

1. **Build DEB dist** (`Ctrl+Shift+B`): build the current working source into `dist/`, using `VERSION` for the package version. No GitHub operation is performed.
2. **Push to GitHub**: review changes, enter a commit message and confirm staging all non-ignored files, committing and pushing `main`. A clean tree can also be pushed. Diverged branches are rejected; there is no force push.
3. **Publish dist**: require authenticated GitHub CLI (`gh auth login`), a clean `main` matching `origin/main`, and a matching version section in `CHANGELOG.md`. Rebuild from the committed source, create a source ZIP and SHA-256 checksums in `dist/`, show release notes and request confirmation before creating the tag and release. Existing releases are never overwritten. Run acceptance tests before publishing; these tasks do not run the test suite automatically.

For subsequent releases, update `VERSION` and `CHANGELOG.md`, build and test, push, then publish. Build outputs are ignored by Git. These tasks are intended for the maintainer's `jackal-kr/synology-image-assistant` repository.

Maintainers can optionally [publish a signed APT repository](docs/APT.md) using VS Code task 4 after a release.
