#!/bin/bash
set -euo pipefail
cd "$(dirname "$(realpath "$0")")/.."
version=$(cat VERSION)
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Invalid release VERSION" >&2; exit 1; }
out=$(realpath -m "${1:-dist}"); mkdir -p "$out"
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
p=$work/pkg; name=synology-image-assistant; root=$p/usr/share/$name
mkdir -p "$p/DEBIAN" "$root" "$p/usr/bin" "$p/usr/lib/systemd/user" "$p/usr/share/applications" "$p/usr/share/icons/hicolor/scalable/apps" "$p/usr/share/icons/hicolor/128x128/apps" "$p/usr/share/doc/$name"
cat > "$p/DEBIAN/control" <<EOF
Package: $name
Version: $version
Architecture: all
Section: graphics
Priority: optional
Maintainer: Synology Image Assistant contributors
Depends: python3, python3-socketio, python3-aiohttp, python3-pil, python3-gi, gir1.2-gtk-4.0 (>= 4.10), gir1.2-adw-1 (>= 1.5), gir1.2-gdkpixbuf-2.0, gir1.2-glib-2.0, ffmpeg, libheif-examples, iproute2, systemd, bash, openssl, libnotify-bin
Conflicts: synology-image-assistant-linux
Description: Unofficial tray companion for Synology Photos
 Python-only media processing for the official Firefox extension.
EOF
cp -a core desktop native-host VERSION LICENSE SECURITY.md README.md CHANGELOG.md docs "$root/"; mkdir -p "$root/scripts"; cp scripts/{setup.py,service.py,run.sh} "$root/scripts/"
chmod +x "$root/native-host/discovery.py"
cat > "$p/usr/bin/$name" <<'EOF'
#!/bin/sh
if [ "${1:-}" = "--settings" ]; then
    exec /usr/bin/synology-image-assistant-settings
fi
exec systemctl --user start synology-image-assistant-tray.service
EOF
cat > "$p/usr/bin/$name-settings" <<'EOF'
#!/bin/sh
# Dedicated GNOME launcher; preserve the compositor activation environment.
umask 077
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/synology-image-assistant"
if mkdir -p "$STATE"; then
    exec >> "$STATE/launcher.log" 2>&1
fi
printf '\n=== Launch: %s ===\n' "$(date -Is)"
systemctl --user start --no-block synology-image-assistant-tray.service
printf '%s\n' 'Opening Settings...'
exec /usr/bin/python3 /usr/share/synology-image-assistant/desktop/settings.py
EOF
cat > "$p/usr/bin/$name-setup" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /usr/share/synology-image-assistant/scripts/setup.py "$@"
EOF
chmod +x "$p/usr/bin/"*
cat > "$p/usr/lib/systemd/user/$name.service" <<EOF
[Unit]
Description=Synology Image Assistant
StartLimitIntervalSec=60
StartLimitBurst=3
[Service]
ExecStart=/usr/bin/python3 /usr/share/$name/scripts/service.py
Restart=on-failure
RestartSec=5
KillMode=mixed
TimeoutStopSec=60
NoNewPrivileges=yes
UMask=0077
EOF
cat > "$p/usr/lib/systemd/user/$name-tray.service" <<EOF
[Unit]
Description=Synology Image Assistant tray
StartLimitIntervalSec=60
StartLimitBurst=3
[Service]
ExecStart=/usr/bin/python3 /usr/share/$name/desktop/tray.py
Restart=on-failure
RestartSec=5
UMask=0077
EOF
cat > "$p/usr/share/applications/io.github.jackal_kr.SynologyImageAssistant.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Synology Image Assistant
Exec=/usr/bin/$name-settings
Icon=/usr/share/synology-image-assistant/desktop/icons/io.github.jackal_kr.SynologyImageAssistant.Community.png
Terminal=false
Categories=Graphics;
StartupNotify=false
StartupWMClass=io.github.jackal_kr.SynologyImageAssistant
DBusActivatable=false
EOF
cp desktop/icons/io.github.jackal_kr.SynologyImageAssistant.svg "$p/usr/share/icons/hicolor/scalable/apps/io.github.jackal_kr.SynologyImageAssistant.Community.svg"
cp desktop/icons/io.github.jackal_kr.SynologyImageAssistant.Community.png "$p/usr/share/icons/hicolor/128x128/apps/"
cp LICENSE "$p/usr/share/doc/$name/copyright"; cp README.md CHANGELOG.md SECURITY.md "$p/usr/share/doc/$name/"; cp docs/*.md "$p/usr/share/doc/$name/"
find "$p" -type d -name __pycache__ -prune -exec rm -rf {} +
dpkg-deb --root-owner-group --build "$p" "$out/${name}_${version}_all.deb"
