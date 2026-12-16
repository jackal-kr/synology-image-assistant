# Synology browser extension — reference protocol

Independent interoperability notes, not an official Synology specification. Primary evidence: unmodified Firefox XPI `synology-image-assistant.xpi`, version 1.0.33, inspected 2026-12-16. Relevant files: `manifest.json`, `js/content.js`, `js/service-worker.js`. The NAS application's web code and the Windows native executable are not described by this XPI. Distinguish observed extension behavior from our implementation constraints below. Do not copy raw production requests containing authorization values into this document.

## Identity and transport (observed)

- Manifest v3, Gecko ID `synofoto-extension@synology.com`, permissions `storage` and `nativeMessaging`; content script matches `*://*/*`. Minimum Photos package version constant `1.7.0-0775`.
- The webpage sends `synofoto_init_port` with a MessagePort. The content script listens on it and forwards messages to the background worker via `chrome.runtime.sendMessage`. The worker also maintains a runtime port named `synofoto_worker` for status notifications. The content script inserts `synofoto-browser-extension-loaded` into the document.
- Native messaging host `com.synology.extension.host`: `chrome.runtime.sendNativeMessage` sends an object with `message` and `data` fields. A successful response supplies `success: true` and `payload` containing `host`, `port`, `protocol`. Failure can contain `notInstalled` and `error`. The worker caches the discovered URL and refreshes it on a connection failure.
- Firefox native messages use a native-endian 32-bit length followed by UTF-8 JSON. Our host responds with localhost `127.0.0.1`, port 18766, protocol `http`. These are Linux implementation choices, not extension-mandated constants.
- Socket.IO client (Engine.IO v4), WebSocket only, default namespace, acknowledgement callback for each request. The worker opens a connection per operation and closes after acknowledgement; 500 ms connection timeout, with one rediscovery/reconnect attempt. This is not a processing timeout. The source does not establish a general end-to-end video processing timeout imposed by the NAS page.

## Page message mapping

| Page request | Response | Socket.IO event |
|---|---|---|
| `synofoto_check_status` | `synofoto_check_status_response` | `capability` |
| `synofoto_thumbnail_request` | `synofoto_thumbnail_response` | `upload` |
| `synofoto_transmit_video_slice_request` | `synofoto_transmit_video_slice_response` | `slice_upload` |
| `synofoto_upload_video_request` | `synofoto_upload_video_response` | `video_upload` |

Responses carry the original `request_id`. Failures propagate `reason` and `code`; slice failures may carry `tempFileName`. Worker-to-client connection error 2011; content-to-worker connection error 2012; native host not installed 4001; native client not running 4002. These are observed extension constants, not exhaustive NAS codes.

### `capability`

Worker emits `{}`; returned fields are merged into `desktopClient` status, with enabled/installed flags. Browser extension status includes its own version, package minimum and default `featureVideoTranscoding`. Our response advertises `version`, `packageMinVersion`, `featureImageConversion`, `supportHevc`, `supportVc1`, `supportVp9`, `supportMpeg2`, `featureVideoTranscoding`, `featureDownload`, `suggestedBatchSize` (see `core/capabilities.py`). These names and values include implementation choices inherited from previous interoperability testing, not all explicitly enumerated by the XPI.

### `upload`

The page supplies `dataURL` and `name`. Worker fetches the data URL into an ArrayBuffer and emits `{arrayBuffer, name, convertThumbnail: true}`. On success expects `success`, `xl`, `sm`, `m`; the content script forwards JPEG previews to the web application. Our implementation returns JPEG data URLs; the browser handles persistence. No NAS address required.

### `slice_upload`

Page supplies `dataURL`, `name`, optional `sliceInfo`, `convertThumbnail` and `keepFile` (both flags default true in content script). Worker converts dataURL to ArrayBuffer and sends those fields unchanged. Success expects `xl`, `sm`, `m` when applicable and `tempFileName`. Prior live testing established chunk continuation with `firstSlice`, `lastSlice`, `tempFileName` and 20 MiB chunks; the XPI itself does not define the complete sliceInfo schema. Our spool uses bounded anonymous temporary files, opaque tokens, exact size checking and expiry. Version 1.0 supports preview generation with retention on the final slice as well as retention-only requests.

### `video_upload`

Content script forwards `tempFileName` (string), `fileSize` (number), `apiURL` (string), `formData` (object), `excludeVideoCodecs` (optional object, default empty array). The worker passes that request object directly to Socket.IO; it may additionally contain the runtime `type` property. Acknowledgement `{success: true}` completes the browser request. Failure propagates reason/code. This proves that the destination URL arrives with the job. No independent DSM login or preconfigured address appears in the XPI.

**Previously observed and implemented NAS contract** (not fully defined by XPI): HTTPS `/webapi/entry.cgi`, exactly query keys `api`, `method`, `version`, `tid`; API `SYNO.FotoTeam.Upload.ConvertedFile`, `method=upload`, `version=3`, nonempty transaction `tid`. Form data: `api`, `method`, integer `version=3`, positive integer `unit_id`, `_dataField=film_h264`. The assistant writes a multipart file field `film_h264`. Previous tests used `excludeVideoCodecs: ["h264"]`; other variants including the XPI default `[]` are not yet validated and are refused by this implementation. The personal-space video API and HTTP destinations are not enabled. NAS response `success: true` is required before marking delivery confirmed. Code 119 is treated as an expired transaction; ambiguous writes are not replayed. Never store or log transaction tokens, full URLs or form bodies.

### `download`

Not emitted by the inspected Firefox 1.0.33 XPI. The 1.0 service does not advertise or enable this event in normal service mode. Do not infer this is unsupported by every future extension or platform.

## Activation and sender identity (observed)

The content script is installed on all matching web pages. It waits for the `synofoto_init_port` message and a supplied MessagePort, then recognizes the request types above. Synology Photos normally initiates this handshake, including when its own Generate preview menu is used. It is not a browser context-menu feature. Recognition of message names is not origin authentication. The inspected initialization handler does not verify the page hostname or `event.origin`; the runtime listener receives sender metadata but does not pass its tab URL to the desktop gateway. `capability` carries an empty object. Only the `video_upload` request supplies an upload destination. Therefore an unmodified extension cannot give the desktop app a reliable active-tab NAS identity; another webpage could imitate the message protocol. The inspected XPI does not establish what validation occurs in the proprietary Windows desktop binary.

## 1.0.1 implementation constraints

The gateway binds to loopback, matches the configured extension origin, limits request sizes/concurrency and forwards acknowledged requests via a private Unix socket. The core validates the exact converted-file upload contract and claims a retained source of matching size. It requires a literal RFC1918 IPv4 destination with a usable kernel route, classifies it as on-link or routed, inspects and pins the HTTPS certificate before conversion, and rechecks the authorized route and pin before sending. No DNS resolution of arbitrary hostnames, proxy environment or redirects. Existing pins must match. A matching Firefox exception from the configured extension profile is useful internal evidence; a mismatching exception blocks first use. A private certificate with no prior record may use automatic trust on first use only on an on-link subnet. Routed private destinations, including VPNs, must have successful system TLS validation, a matching permanent Firefox exception from the configured profile, or a matching stored pin. Warnings are emitted on policy failures; normal delivery does not require user confirmation. Details and limits: [SECURITY_MODEL.md](SECURITY_MODEL.md).

## Acceptance checks

Use the unmodified extension. Verify installed/ready, JPEG and HEIC previews, multi-slice video thumbnail, retained source, first-use automatic local delivery, repeat delivery, separate destinations, routed private delivery with matching certificate evidence, refusal of unknown certificates over routed networks, route-change refusal and public destination rejection, changed certificate, no redirects, clean exit. Successful preview generation or original playback does not prove that `video_upload` was requested. Actual NAS video delivery remains a live acceptance test. Never include authenticated URLs or transaction tokens in reports.

Reference XPI SHA-256: `a6cdadc05e67f0b06487b8554c3524335a068fd69f4290dbcdd88938e540768c`.

### Maintenance behavior in 1.0.1

Routine browser connection cycles are coalesced in diagnostics using a 90-second absence threshold. This does not change any message, handshake, capability, acknowledgement or media-processing contract. The gateway stops new admission and closes idle WebSocket connections during orderly shutdown. The normal application Exit still drains active core requests first; interrupted or uncertain NAS delivery is not automatically replayed.
