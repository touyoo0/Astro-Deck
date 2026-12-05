#!/usr/bin/env bash
# Collect non-system shared libraries needed by staged Astro-Deck binaries
# into <stage-dir>/lib so the runtime archive works on SteamOS without extra
# system packages.
#
# Core system, glibc, graphics driver (Vulkan/Mesa/DRM/X11/Wayland) and audio
# daemon (PipeWire/Pulse/ALSA) libraries are intentionally excluded so the
# host's SteamOS drivers and libc are always used.
#
# Usage: Tools/linux/bundle-libs.sh <stage-dir>
set -euo pipefail

STAGE="${1:?usage: bundle-libs.sh <stage-dir>}"
LIBDIR="$STAGE/lib"
mkdir -p "$LIBDIR"

should_exclude() {
    local name="$1"
    case "$name" in
        linux-vdso.so.*|ld-linux*.so.*) return 0 ;;
        libc.so.*|libm.so.*|libdl.so.*|librt.so.*|libpthread.so.*|libresolv.so.*|libutil.so.*|libnsl.so.*|libanl.so.*) return 0 ;;
        libgcc_s.so.*|libstdc++.so.*|libgomp.so.*) return 0 ;;
        libvulkan.so.*|libGL.so.*|libGLX.so.*|libGLdispatch.so.*|libEGL.so.*|libOpenGL.so.*|libdrm*.so.*|libgbm.so.*) return 0 ;;
        libX11*.so.*|libXext.so.*|libXrender.so.*|libXi.so.*|libXrandr.so.*|libXcursor.so.*|libXfixes.so.*|libXss.so.*|libXtst.so.*|libXau.so.*|libXdmcp.so.*|libxcb*.so.*) return 0 ;;
        libwayland-*.so.*|libxkbcommon*.so.*) return 0 ;;
        libdbus-1.so.*|libudev.so.*|libsystemd.so.*|libcap.so.*|libmount.so.*|libblkid.so.*|libselinux.so.*|libpcre2-*.so.*|libgcrypt.so.*|libgpg-error.so.*|liblz4.so.*|liblzma.so.*|libzstd.so.*) return 0 ;;
        libpipewire-0.3.so.*|libpulse*.so.*|libasound.so.*|libsndfile.so.*) return 0 ;;
        libfontconfig.so.*|libfreetype.so.*|libexpat.so.*|libuuid.so.*|libz.so.*) return 0 ;;
        lib*.prx|kyty_gpu.so) return 0 ;;
        *) return 1 ;;
    esac
}

declare -A COPIED=()

scan_binary() {
    local bin="$1"
    [ -f "$bin" ] || return 0
    local line soname resolved
    while IFS= read -r line; do
        # Match: "  libfoo.so.1 => /usr/lib/x86_64-linux-gnu/libfoo.so.1 (0x...)"
        if [[ "$line" =~ ^[[:space:]]*([^[:space:]]+)[[:space:]]*=\>[[:space:]]*([^[:space:]]+) ]]; then
            soname="${BASH_REMATCH[1]}"
            resolved="${BASH_REMATCH[2]}"
            [ "$resolved" = "not" ] && continue
            [ -f "$resolved" ] || continue
            # Skip libraries already inside the staging directory.
            case "$resolved" in
                "$STAGE"/*) continue ;;
            esac
            if should_exclude "$soname"; then
                continue
            fi
            if [ -z "${COPIED[$soname]+x}" ]; then
                cp -L "$resolved" "$LIBDIR/$soname"
                COPIED["$soname"]="$resolved"
                echo "  bundled $soname <- $resolved"
                scan_binary "$LIBDIR/$soname"
            fi
        fi
    done < <(ldd "$bin" 2>/dev/null || true)
}

echo "== bundling non-system shared libraries into $LIBDIR"
TARGETS=()
[ -f "$STAGE/Build/kyty-gpu/kyty_gpu.so" ] && TARGETS+=("$STAGE/Build/kyty-gpu/kyty_gpu.so")
[ -f "$STAGE/Build/anyps5-hybrid/core/relinker/relinker" ] && TARGETS+=("$STAGE/Build/anyps5-hybrid/core/relinker/relinker")
[ -f "$STAGE/tools/ps5pkgx" ] && TARGETS+=("$STAGE/tools/ps5pkgx")
[ -f "$STAGE/AstroHybrid" ] && TARGETS+=("$STAGE/AstroHybrid")
for prx in "$STAGE"/Build/anyps5-hybrid/core/libs/libs/*.prx; do
    [ -f "$prx" ] && TARGETS+=("$prx")
done

for target in "${TARGETS[@]}"; do
    scan_binary "$target"
done

echo "== bundled ${#COPIED[@]} shared libraries"
