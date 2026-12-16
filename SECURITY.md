# Security policy

Synology Image Assistant is an unofficial independent project. Version 1.0.1 is not independently security audited or production certified.

## Trust model

- Use a trusted desktop account, a dedicated conventional Firefox profile if practical, and the unmodified official Synology browser extension. The gateway binds to IPv4 loopback and accepts the configured extension origin. An Origin header is not authentication against malicious local software, nor proof of the originating website. Do not expose port 18766 to the LAN or internet.
- The private Unix socket, state, spool and trust directories restrict access to the desktop user. The desktop user and programs acting as that user remain trusted. Temporary media and cached derivatives are not encrypted by the assistant.
- Video delivery is restricted by the automatic local-network policy described in [Security model](docs/SECURITY_MODEL.md). The extension does not forward the originating webpage URL. On-link first-use trust is a deliberate usability tradeoff, not proof of NAS identity; routed private networks (including VPNs) require established certificate evidence. Changed pins are rejected. No routine approval UI.
- Do not share full authenticated URLs, request bodies, raw Firefox extension traffic, cookies, passwords or session tokens. Diagnostic records use a fixed event schema and exclude raw request data, session credentials, media filenames and media content. Exported reports contain private network identifiers. Review them before sharing.
- The assistant generates derivatives, not replacements of original media. It does not use direct NAS database or filesystem modifications. Ambiguous video delivery is not automatically replayed.
- FFmpeg, Pillow and libheif decode potentially untrusted media. Resource limits and format/protocol checks reduce exposure, but are not a security sandbox. Keep Ubuntu and media dependencies updated. Do not process media from untrusted sources in a high-security environment.

## Reporting a vulnerability

Do not post credentials, private NAS addresses, personal media or exploitable details in public issues. Contact the repository maintainer privately if possible. For non-sensitive reproducible problems, use GitHub Issues with the assistant version, operating system, Firefox/Photos versions, and sanitized fixed error descriptions. The maintainer has not established a guaranteed response time or a formal vulnerability disclosure program.

See [the protocol reference](docs/BROWSER_EXTENSION_PROTOCOL.md) for limits and acceptance criteria.
