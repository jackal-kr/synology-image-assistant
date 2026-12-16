# Troubleshooting — 1.0.0

The assistant is designed to run unattended. It does not require a separate DSM login, NAS address configuration or a normal approval dialog. Previews and converted video delivery are distinct operations: a successful thumbnail or original video playback is not proof that the NAS has accepted a converted video.

## Export debug logs

1. Reproduce the problem in Synology Photos (for example, choose **Generate preview** on a video).
2. Open Settings from the tray or GNOME application menu.
3. Choose **Export debug logs** and save the text report. The report contains service health, detected codec status and retained structured diagnostic events, oldest first, with UTC timestamps.
4. Review the report before sharing. Private IP addresses, ports, network interface names and route information can be present. Raw browser traffic, authentication URLs, tokens, cookies, passwords, media filenames and file contents are excluded from the structured report. Do not share raw journal or network captures without reviewing them separately.

Diagnostic events are retained across restarts in `${XDG_STATE_HOME:-$HOME/.local/state}/synology-image-assistant/diagnostics/`, with private directory/file permissions and rotation of five files, each limited to 1 MiB. Events recorded before this logging implementation are not reconstructed. Logging failures do not bypass security checks or interrupt normal media processing. If the report says diagnostics are unavailable, check ownership, permissions and free space in the state directory.

The report is intentionally in a common technical vocabulary (English) for support. User-visible security notifications are localized to the selected interface language.

## Clear debug logs

In General Settings, select **Clear debug logs**, then confirm the destructive action. Cancel is the default. The current and rotated event files are removed under the shared writer lock; logging resumes automatically. This does not stop processing or remove preferences, trust records, media, delivery state, separate launcher/system logs or exported reports. Export first to retain the history. The automatic five-file, 1 MiB-per-file retention limit applies regardless of manual clearing.

## Security and delivery failures

| Reason in report | Meaning and action |
|---|---|
| `private_address_required` | The upload destination is not a supported RFC1918 IPv4 address. Open Photos using its private HTTPS IPv4 address. Public addresses, hostnames and IPv6 are not enabled for video delivery in this release. |
| `route_unavailable`, `route_invalid` | No usable private route. Check LAN, VPN or private subnet routing. |
| `route_changed` | The route changed during certificate inspection or processing. Reconnect and request a fresh preview. |
| `certificate_untrusted_routed` | A routed destination lacks an existing matching pin, system-verified TLS or matching Firefox certificate exception. Verify NAS identity independently before establishing trust. |
| `certificate_changed`, `upload_certificate_failed` | A previously pinned certificate no longer matches, or the actual upload handshake failed verification. Verify the NAS certificate independently; never discard a pin blindly. |
| `firefox_mismatch` | The certificate differs from a permanent Firefox exception for the configured extension profile and endpoint. Review the Firefox exception and the actual NAS certificate. |
| `certificate_expired`, `certificate_not_yet_valid` | Renew the certificate or correct the system clock as appropriate. |
| `certificate_inspection_failed` | Check HTTPS reachability and whether the NAS presents a valid certificate. |
| `trust_store_failed` | Check private state/configuration ownership, permissions and available storage. |
| `invalid_upload`, `invalid_media` | The upload contract or retained source was invalid. Reopen Photos and generate a fresh preview. |
| `redirect_refused` | The NAS attempted to redirect the upload. Check the original HTTPS endpoint. |
| `trust_revoked` | A stored trust record was deliberately revoked. Review it before retrying. |
| `upload_finished` with code 2025 | An upload did not complete, commonly due to policy/connection failure or an expired transaction. Resolve the preceding error, then let Photos issue fresh authorization. |
| `upload_finished` with code 2023 | Delivery outcome is uncertain; inspect Photos before taking further action. The assistant will not replay an uncertain write automatically. |

### VPN example

A laptop on `10.16.0.2` reaches a home NAS at `192.168.1.7` through `tun0` and gateway `10.16.0.1`. This is a routed private destination. If the NAS's certificate matches a saved pin or the appropriate Firefox exception, or passes system TLS verification, the connection is authorized without a dialog. An unknown self-signed certificate is not automatically trusted over a routed connection. Tunnel names alone do not authenticate a VPN.

A successful report contains a `security_route` event with `route: routed`, followed by `security_certificate` with the verification method (`stored_pin`, `firefox_exception` or `system_ca`). A `conversion_finished` event indicates that a derivative was created; only `upload_finished` with `success: true` and code 0 indicates NAS API confirmation.

For an untrusted certificate, verify the SHA-256 fingerprint using a trusted NAS administration channel. If using a Firefox exception, it must be a permanent exception for the exact IP and HTTPS port in the configured Firefox profile. Do not accept an unknown certificate merely to silence a warning. A changed existing pin requires administrator review with the service stopped; see [Security model](SECURITY_MODEL.md).

## Read-only checks from a terminal

For the example above:

```sh
ip route get 192.168.1.7
systemctl --user is-active synology-image-assistant.service synology-image-assistant-tray.service
curl --noproxy '*' -sS http://127.0.0.1:18766/health
```

These commands do not change the route or certificate trust. If the assistant is not ready, check that the official Firefox extension is installed and restart the assistant. For installation/activation issues, log out and back in to refresh the GNOME desktop entries. Do not post private addresses or session credentials in public issues.
