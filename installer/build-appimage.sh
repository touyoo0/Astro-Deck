#!/usr/bin/env bash
# Build AstroDeck-Setup-x86_64.AppImage from installer/AstroDeck-Setup.py.
#
# Usage:
#   installer/build-appimage.sh [output-path]
#
# Environment:
#   APPIMAGETOOL   Path to appimagetool binary (default: appimagetool in PATH)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="${1:-$ROOT/AstroDeck-Setup-x86_64.AppImage}"
APPDIR="$ROOT/build/AstroDeck-Setup.AppDir"
SHARE="$APPDIR/usr/share/astro-deck-setup"

rm -rf "$APPDIR"
mkdir -p "$SHARE/art/steam"

cp -a "$ROOT/installer/AstroDeck-Setup.py" "$SHARE/"
cp -a "$ROOT/installer/steam_shortcuts.py" "$SHARE/"
cp -a "$ROOT/installer/art/steam/." "$SHARE/art/steam/"
chmod +x "$SHARE/AstroDeck-Setup.py"

cp -a "$ROOT/installer/art/steam/icon.png" "$APPDIR/astro-deck-setup.png"

cat > "$APPDIR/astro-deck-setup.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Astro-Deck Setup
Comment=One-click Steam Deck installer for Astro Bot
Exec=AppRun
Icon=astro-deck-setup
Categories=Game;Utility;
Terminal=false
EOF

cat > "$APPDIR/AppRun" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
APPDIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONPATH="$APPDIR/usr/share/astro-deck-setup${PYTHONPATH:+:$PYTHONPATH}"
exec python3 "$APPDIR/usr/share/astro-deck-setup/AstroDeck-Setup.py" "$@"
EOF
chmod +x "$APPDIR/AppRun"

APPIMAGETOOL="${APPIMAGETOOL:-appimagetool}"
if ! command -v "$APPIMAGETOOL" >/dev/null 2>&1 && [ ! -x "$APPIMAGETOOL" ]; then
    echo "build-appimage.sh: appimagetool not found (set APPIMAGETOOL=/path/to/appimagetool)" >&2
    exit 1
fi

ARCH=x86_64 "$APPIMAGETOOL" --appimage-extract-and-run "$APPDIR" "$OUT" 2>/dev/null || \
    ARCH=x86_64 "$APPIMAGETOOL" "$APPDIR" "$OUT"
chmod +x "$OUT"
sha256sum "$OUT" | tee "${OUT}.sha256"
echo "== built $OUT"
