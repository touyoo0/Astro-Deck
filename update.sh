#!/usr/bin/env bash
# Astro-Deck — Auto-updater for Steam Deck (SteamOS).
#
# Queries GitHub Releases for touyoo0/Astro-Deck, downloads AstroDeck-runtime-*.tar.gz
# and its .sha256 digest, verifies integrity, and updates ONLY runtime/launcher files
# without ever touching the game .pkg/dump, saves (_sd_mem, _sd, _trophy), mods/, or
# user config (astro-deck.env).
#
# Writes atomic progress updates to build/update.progress:
#   <fraction 0..1 or -1> <message>
#   error <message>
#
# Usage:
#   ./update.sh                        Check, download, verify and apply latest release
#   ./update.sh --check                Check for a newer release without installing
#   ./update.sh --archive <file.tar.gz> [--sha256 <file.sha256>]   Apply a local archive
#   ./update.sh --force                Install even if version is equal/older
#   ./update.sh --help                 Show this help message
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${ASTRO_DECK_REPO:-touyoo0/Astro-Deck}"
API_URL="${ASTRO_DECK_RELEASES_API:-https://api.github.com/repos/${REPO}/releases}"
PROGRESS_DIR="$ROOT/build"
PROGRESS_FILE="$PROGRESS_DIR/update.progress"
VERSION_FILE="$PROGRESS_DIR/version.txt"

CHECK_ONLY=0
FORCE=0
LOCAL_ARCHIVE=""
LOCAL_SHA256=""

usage() {
    sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed -n 's/^# \{0,1\}//p'
}

write_progress() {
    local status="$1"
    shift
    local msg="$*"
    mkdir -p "$PROGRESS_DIR"
    local tmp="${PROGRESS_FILE}.tmp.$$"
    printf '%s %s\n' "$status" "$msg" > "$tmp"
    mv -f "$tmp" "$PROGRESS_FILE"
}

fail_update() {
    local msg="$*"
    if [ "$CHECK_ONLY" = "0" ]; then
        write_progress "error" "$msg"
    fi
    echo "update.sh: error: $msg" >&2
    exit 1
}

read_current_version() {
    if [ -n "${ASTRO_DECK_CURRENT_VERSION:-}" ]; then
        echo "${ASTRO_DECK_CURRENT_VERSION#v}"
        return
    fi
    if [ -f "$VERSION_FILE" ]; then
        tr -d ' \t\r\n' < "$VERSION_FILE" | sed 's/^v//'
        return
    fi
    echo "0.0.0"
}

version_is_newer() {
    python3 - "$1" "$2" <<'PY'
import sys
def parts(v: str) -> list[int]:
    v = v.lstrip("vV").split("-", 1)[0].split("+", 1)[0]
    out = []
    for p in v.split("."):
        try:
            out.append(int(p))
        except ValueError:
            out.append(0)
    return out
a, b = parts(sys.argv[1]), parts(sys.argv[2])
n = max(len(a), len(b))
a += [0] * (n - len(a))
b += [0] * (n - len(b))
sys.exit(0 if a > b else 1)
PY
}

while [ $# -gt 0 ]; do
    case "$1" in
        -h|--help)
            usage
            exit 0
            ;;
        --check)
            CHECK_ONLY=1
            shift
            ;;
        --force)
            FORCE=1
            shift
            ;;
        --archive)
            [ $# -ge 2 ] || fail_update "--archive requires a path"
            LOCAL_ARCHIVE="$2"
            shift 2
            ;;
        --sha256)
            [ $# -ge 2 ] || fail_update "--sha256 requires a path"
            LOCAL_SHA256="$2"
            shift 2
            ;;
        *)
            fail_update "unknown option: $1"
            ;;
    esac
done

CURRENT_VER="$(read_current_version)"

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/astro-deck-update.XXXXXX")"
cleanup() {
    rm -rf "$TMP_DIR"
}
trap cleanup EXIT

RELEASE_TAG=""
ASSET_NAME=""
ASSET_URL=""
SHA_URL=""
ASSET_DIGEST=""

query_release() {
    local json_file="$TMP_DIR/releases.json"
    if [[ "$API_URL" == file://* ]]; then
        cp "${API_URL#file://}" "$json_file" || fail_update "cannot read local releases feed $API_URL"
    elif command -v curl >/dev/null 2>&1; then
        curl -fsSL --connect-timeout 15 --max-time 30 \
            -H "Accept: application/vnd.github+json" \
            -H "User-Agent: Astro-Deck-Updater" \
            "$API_URL" -o "$json_file" || fail_update "unable to reach GitHub releases API"
    else
        python3 - "$API_URL" "$json_file" <<'PY' || fail_update "unable to reach GitHub releases API"
import sys, urllib.request
req = urllib.request.Request(sys.argv[1], headers={"Accept": "application/vnd.github+json", "User-Agent": "Astro-Deck-Updater"})
with urllib.request.urlopen(req, timeout=30) as r, open(sys.argv[2], "wb") as f:
    f.write(r.read())
PY
    fi

    local parsed
    parsed="$(python3 - "$json_file" <<'PY'
import json, sys
releases = json.load(open(sys.argv[1], encoding="utf-8"))
if isinstance(releases, dict):
    releases = [releases]
for rel in releases:
    if rel.get("prerelease") or rel.get("draft"):
        continue
    tag = str(rel.get("tag_name") or "").strip()
    assets = rel.get("assets") or []
    tar_asset = None
    sha_asset = None
    for a in assets:
        name = str(a.get("name") or "")
        low = name.lower()
        if low.startswith("astrodeck-runtime-") and low.endswith(".tar.gz"):
            tar_asset = a
            break
    if not tar_asset:
        continue
    want_sha = tar_asset["name"] + ".sha256"
    for a in assets:
        if a.get("name") == want_sha:
            sha_asset = a
            break
    digest = str(tar_asset.get("digest") or "")
    if digest.lower().startswith("sha256:"):
        digest = digest[7:]
    else:
        digest = ""
    print("\t".join([
        tag,
        tar_asset.get("name", ""),
        tar_asset.get("browser_download_url", ""),
        sha_asset.get("browser_download_url", "") if sha_asset else "",
        digest,
    ]))
    sys.exit(0)
sys.exit(1)
PY
)" || fail_update "no AstroDeck-runtime release archive found on $REPO"

    IFS=$'\t' read -r RELEASE_TAG ASSET_NAME ASSET_URL SHA_URL ASSET_DIGEST <<<"$parsed"
}

download_file() {
    local url="$1"
    local dst="$2"
    local report_progress="${3:-0}"
    if [[ "$url" == file://* ]]; then
        cp "${url#file://}" "$dst" || fail_update "cannot copy $url"
        [ "$report_progress" = "1" ] && write_progress "0.65" "Archive downloaded"
        return 0
    fi
    python3 - "$url" "$dst" "$report_progress" "$PROGRESS_FILE" <<'PY' || fail_update "download failed: $url"
import os, sys, urllib.request
url, dst, report, pfile = sys.argv[1], sys.argv[2], sys.argv[3] == "1", sys.argv[4]
def write_p(frac: float, msg: str) -> None:
    if not report:
        return
    tmp = f"{pfile}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(f"{frac:.3f} {msg}\n")
    os.replace(tmp, pfile)
req = urllib.request.Request(url, headers={"User-Agent": "Astro-Deck-Updater"})
with urllib.request.urlopen(req, timeout=300) as r, open(dst, "wb") as out:
    total = int(r.headers.get("Content-Length") or 0)
    done = 0
    last_pct = -1
    while True:
        chunk = r.read(256 * 1024)
        if not chunk:
            break
        out.write(chunk)
        done += len(chunk)
        if total > 0:
            pct = min(100, done * 100 // total)
            if pct != last_pct:
                last_pct = pct
                # Map download phase to 0.10 .. 0.65
                write_p(0.10 + 0.55 * (done / total), f"Downloading update ({pct}%)...")
PY
}

verify_sha256() {
    local archive="$1"
    local expected="$2"
    [ -n "$expected" ] || fail_update "missing SHA-256 digest for $(basename "$archive")"
    local actual
    actual="$(sha256sum "$archive" | awk '{print tolower($1)}')"
    expected="$(printf '%s' "$expected" | tr 'A-F' 'a-f' | awk '{print $1}')"
    if [ "$actual" != "$expected" ]; then
        fail_update "SHA-256 checksum mismatch (expected $expected, got $actual)"
    fi
}

# Preserve user data strictly: never overwrite saves, trophies, mods, game dump/pkg, or user env.
is_protected_relpath() {
    local rel="$1"
    case "$rel" in
        mods|mods/*|Game|Game/*|Logs|Logs/*|astro-deck.env|build/update.progress*|build/version.txt)
            return 0 ;;
        Build/RunHybrid/_sd_mem|Build/RunHybrid/_sd_mem/*|Build/RunHybrid/_sd|Build/RunHybrid/_sd/*|Build/RunHybrid/_trophy|Build/RunHybrid/_trophy/*)
            return 0 ;;
        Build/Run/_sd_mem|Build/Run/_sd_mem/*|Build/Run/_sd|Build/Run/_sd/*|Build/Run/_trophy|Build/Run/_trophy/*)
            return 0 ;;
        Build/RunHybrid/app0|Build/RunHybrid/app0/*|Build/RunHybrid/app0-image.txt|Build/RunHybrid/app0.zar)
            return 0 ;;
        Build/Run/app0|Build/Run/app0/*|Build/Run/app0-image.txt|Build/Run/app0.zar)
            return 0 ;;
        Build/PkgSource|Build/PkgSource/*|Build/ZarSource|Build/ZarSource/*)
            return 0 ;;
        *)
            return 1 ;;
    esac
}

apply_staged_runtime() {
    local stage="$1"
    local src rel dst parent tmp_dst

    while IFS= read -r -d '' src; do
        rel="${src#"$stage"/}"
        [ -n "$rel" ] || continue
        if is_protected_relpath "$rel"; then
            continue
        fi
        dst="$ROOT/$rel"
        parent="$(dirname "$dst")"
        mkdir -p "$parent"
        # Atomic replacement so running binaries/scripts (AstroHybrid, astro-deck.sh, update.sh) stay safe.
        tmp_dst="${dst}.new.$$"
        cp -a "$src" "$tmp_dst"
        mv -f "$tmp_dst" "$dst"
    done < <(find "$stage" -mindepth 1 \( -type f -o -type l \) -print0)
}

if [ -n "$LOCAL_ARCHIVE" ]; then
    [ -f "$LOCAL_ARCHIVE" ] || fail_update "archive not found: $LOCAL_ARCHIVE"
    ARCHIVE_PATH="$LOCAL_ARCHIVE"
    ASSET_NAME="$(basename "$LOCAL_ARCHIVE")"
    RELEASE_TAG="${ASTRO_DECK_TARGET_VERSION:-local}"
    EXPECTED_SHA=""
    if [ -n "$LOCAL_SHA256" ]; then
        [ -f "$LOCAL_SHA256" ] || fail_update "sha256 file not found: $LOCAL_SHA256"
        EXPECTED_SHA="$(awk '{print $1}' "$LOCAL_SHA256")"
    elif [ -f "${LOCAL_ARCHIVE}.sha256" ]; then
        EXPECTED_SHA="$(awk '{print $1}' "${LOCAL_ARCHIVE}.sha256")"
    fi
    if [ "$CHECK_ONLY" = "1" ]; then
        echo "available $RELEASE_TAG $ASSET_NAME"
        exit 0
    fi
    write_progress "0.10" "Using local archive $ASSET_NAME..."
else
    [ "$CHECK_ONLY" = "0" ] && write_progress "-1" "Checking touyoo0/Astro-Deck releases..."
    query_release
    NEW_VER="${RELEASE_TAG#v}"
    if [ "$FORCE" != "1" ] && ! version_is_newer "$NEW_VER" "$CURRENT_VER"; then
        if [ "$CHECK_ONLY" = "1" ]; then
            echo "up-to-date v$CURRENT_VER"
            exit 0
        fi
        write_progress "1.0" "Already up to date (v$CURRENT_VER)"
        exit 0
    fi
    if [ "$CHECK_ONLY" = "1" ]; then
        echo "available $RELEASE_TAG $ASSET_NAME"
        exit 0
    fi

    ARCHIVE_PATH="$TMP_DIR/$ASSET_NAME"
    write_progress "0.10" "Downloading $ASSET_NAME..."
    download_file "$ASSET_URL" "$ARCHIVE_PATH" "1"

    EXPECTED_SHA="$ASSET_DIGEST"
    if [ -n "$SHA_URL" ]; then
        SHA_PATH="$TMP_DIR/${ASSET_NAME}.sha256"
        write_progress "0.68" "Downloading SHA-256 digest..."
        download_file "$SHA_URL" "$SHA_PATH" "0"
        EXPECTED_SHA="$(awk '{print $1}' "$SHA_PATH")"
    fi
fi

if [ -n "${EXPECTED_SHA:-}" ]; then
    write_progress "0.72" "Verifying SHA-256 checksum..."
    verify_sha256 "$ARCHIVE_PATH" "$EXPECTED_SHA"
elif [ -z "$LOCAL_ARCHIVE" ]; then
    fail_update "release $RELEASE_TAG has no SHA-256 checksum; refusing unverified update"
fi

STAGE_DIR="$TMP_DIR/stage"
mkdir -p "$STAGE_DIR"
write_progress "0.78" "Extracting runtime archive..."
tar -xzf "$ARCHIVE_PATH" -C "$STAGE_DIR" || fail_update "failed to extract $ASSET_NAME"

write_progress "0.86" "Updating Astro-Deck runtime files..."
apply_staged_runtime "$STAGE_DIR"

# Refresh hybrid runtime symlinks/libs if an existing installation is present,
# without ever touching saves, mods, or the game image/dump.
if [ -f "$ROOT/Build/Run/AstroBot" ] && [ -f "$ROOT/Build/kyty-gpu/kyty_gpu.so" ] && [ -f "$ROOT/Tools/linux/make-run-hybrid.py" ]; then
    write_progress "0.93" "Refreshing hybrid runtime libraries..."
    python3 "$ROOT/Tools/linux/make-run-hybrid.py" >/dev/null 2>&1 || true
    if [ -f "$ROOT/Build/RunHybrid/AstroBot" ] && [ -f "$ROOT/Tools/linux/patch_game.py" ]; then
        python3 "$ROOT/Tools/linux/patch_game.py" --run "$ROOT/Build/RunHybrid" >/dev/null 2>&1 || true
    fi
fi

mkdir -p "$PROGRESS_DIR"
printf '%s\n' "${RELEASE_TAG#v}" > "$VERSION_FILE"
write_progress "1.0" "Update $RELEASE_TAG installed — ready to restart"
echo "update.sh: updated to $RELEASE_TAG"
