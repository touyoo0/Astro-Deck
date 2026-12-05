#!/usr/bin/env bash
# Astro-Deck — Steam Deck (SteamOS) entry point for Astro Bot native port.
#
# Usage:
#   ./astro-deck.sh                           Start the Astro-Deck Home Screen (or game if no GUI)
#   ./astro-deck.sh --direct                  Launch Astro Bot directly (skip Home Screen)
#   ./astro-deck.sh --launcher                Force launching the Avalonia GUI / Home Screen
#   ./astro-deck.sh --profile <name>          Steam Deck profile: balanced (default), lcd40, oled45, battery, quality
#   ./astro-deck.sh --res <preset>            Internal render resolution: 540p, 600p, 720p, 720p-169, dynamic
#   ./astro-deck.sh --fps <30|40|45|60>       Frame rate limit (frame pacing for LCD 60Hz / OLED 90Hz)
#   ./astro-deck.sh --image <path>            Mount a .pkg/.zar/.ffpfsc/.exfat image via APS5_APP0_IMAGE
#   ./astro-deck.sh --setup <dump_dir|.pkg>   Unwrap, relink and prepare Build/RunHybrid
#   ./astro-deck.sh --check-env               Print resolved runtime environment and exit
#   ./astro-deck.sh --help                    Show this help message
#
# Optional config file:
#   $ROOT/astro-deck.env (KEY=VALUE lines; does not override variables already set in the environment)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_DIR="${ASTRO_DECK_RUN_DIR:-$ROOT/Build/RunHybrid}"
EXE_OVERRIDE="${ASTRO_DECK_EXE:-}"
PROFILE_OVERRIDE=""
RES_OVERRIDE=""
FPS_OVERRIDE=""
MODE="auto"
EXTRA_ARGS=()

usage() {
    sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed -n 's/^# \{0,1\}//p'
}

# Load optional astro-deck.env without clobbering caller-supplied environment variables.
load_env_file() {
    local env_file="$1"
    [ -f "$env_file" ] || return 0
    local line key val
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%$'\r'}"
        case "$line" in
            ''|'#'*) continue ;;
        esac
        if [[ "$line" == *=* ]]; then
            key="${line%%=*}"
            val="${line#*=}"
            key="${key#"${key%%[![:space:]]*}"}"
            key="${key%"${key##*[![:space:]]}"}"
            if [[ "$val" =~ ^\"(.*)\"$ ]] || [[ "$val" =~ ^\'(.*)\'$ ]]; then
                val="${BASH_REMATCH[1]}"
            fi
            if [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] && [ -z "${!key+x}" ]; then
                export "$key=$val"
            fi
        fi
    done < "$env_file"
}

while [ $# -gt 0 ]; do
    case "$1" in
        -h|--help)
            usage
            exit 0
            ;;
        --direct|--game)
            MODE="direct"
            shift
            ;;
        --launcher)
            MODE="launcher"
            shift
            ;;
        --check-env)
            MODE="check-env"
            shift
            ;;
        --profile)
            [ $# -ge 2 ] || { echo "astro-deck: --profile requires a name (balanced|lcd40|oled45|battery|quality)" >&2; exit 1; }
            PROFILE_OVERRIDE="$2"
            shift 2
            ;;
        --res)
            [ $# -ge 2 ] || { echo "astro-deck: --res requires a preset (540p|600p|720p|720p-169|dynamic)" >&2; exit 1; }
            RES_OVERRIDE="$2"
            shift 2
            ;;
        --fps)
            [ $# -ge 2 ] || { echo "astro-deck: --fps requires a number (30|40|45|60)" >&2; exit 1; }
            FPS_OVERRIDE="$2"
            shift 2
            ;;
        --image)
            [ $# -ge 2 ] || { echo "astro-deck: --image requires a file path" >&2; exit 1; }
            export APS5_APP0_IMAGE="$2"
            shift 2
            ;;
        --setup)
            [ $# -ge 2 ] || { echo "astro-deck: --setup requires a game dump directory or .pkg/.exfat image" >&2; exit 1; }
            GAME_SRC="$2"
            shift 2
            python3 "$ROOT/Tools/linux/astrohybrid.py" setup --game "$GAME_SRC"
            python3 "$ROOT/Tools/linux/astrohybrid.py" setup --hybrid --game "$GAME_SRC"
            exit 0
            ;;
        --)
            shift
            EXTRA_ARGS+=("$@")
            break
            ;;
        *)
            EXTRA_ARGS+=("$1")
            shift
            ;;
    esac
done

load_env_file "$ROOT/astro-deck.env"

# Resolve Steam Deck profile defaults (balanced, lcd40, oled45, battery, quality).
PROFILE="${PROFILE_OVERRIDE:-${ASTRO_DECK_PROFILE:-balanced}}"
case "$PROFILE" in
    balanced|lcd40)
        DEFAULT_RES="540p"
        DEFAULT_FPS="40"
        DEFAULT_NONRT="1"
        ;;
    oled45)
        DEFAULT_RES="600p"
        DEFAULT_FPS="45"
        DEFAULT_NONRT="1"
        ;;
    battery)
        DEFAULT_RES="540p"
        DEFAULT_FPS="30"
        DEFAULT_NONRT="1"
        ;;
    quality)
        DEFAULT_RES="720p"
        DEFAULT_FPS="30"
        DEFAULT_NONRT="1"
        ;;
    *)
        echo "astro-deck: unknown profile '$PROFILE' (expected balanced, lcd40, oled45, battery or quality)" >&2
        exit 1
        ;;
esac

export ASTRO_DECK_PROFILE="$PROFILE"
export ASTRO_DECK_INTERNAL_RES="${RES_OVERRIDE:-${ASTRO_DECK_INTERNAL_RES:-$DEFAULT_RES}}"
export ASTRO_DECK_NONRT="${ASTRO_DECK_NONRT:-$DEFAULT_NONRT}"
export ASTRO_DECK_ASPECT_1610="${ASTRO_DECK_ASPECT_1610:-1}"

# Strip Steam Linux Runtime (ubuntu12_32/steam-runtime) paths injected by Steam
# Gaming Mode, which ship ancient libstdc++/libcrypto that crash .NET 8 and Kyty.
sanitize_ld_library_path() {
    local raw="${1:-}"
    local cleaned=""
    local IFS=':'
    local entry
    for entry in $raw; do
        [ -n "$entry" ] || continue
        case "$entry" in
            *steam-runtime*|*ubuntu12_32*|*ubuntu12_64*|*pressure-vessel*) continue ;;
        esac
        cleaned="${cleaned:+$cleaned:}$entry"
    done
    printf '%s' "$cleaned"
}

CLEAN_LD="$(sanitize_ld_library_path "${LD_LIBRARY_PATH:-}")"
if [ -d "$ROOT/lib" ]; then
    export LD_LIBRARY_PATH="${CLEAN_LD:+$CLEAN_LD:}$ROOT/lib"
elif [ -n "$CLEAN_LD" ]; then
    export LD_LIBRARY_PATH="$CLEAN_LD"
else
    unset LD_LIBRARY_PATH
fi

# Unset Steam Overlay LD_PRELOAD by default (32-bit gameoverlayrenderer.so can break
# .NET 8 Avalonia and Vulkan layers on SteamOS). Opt in with ASTRO_DECK_KEEP_PRELOAD=1.
if [ "${ASTRO_DECK_KEEP_PRELOAD:-0}" != "1" ] && [ -n "${LD_PRELOAD:-}" ]; then
    unset LD_PRELOAD
fi

# Detect Steam Deck Gaming Mode / Gamescope session.
IN_GAMING_MODE=0
if [ -n "${GAMESCOPE_WAYLAND_DISPLAY:-}" ] || [ "${STEAM_GAMEPADUI:-0}" = "1" ] || [ "${SteamDeck:-0}" = "1" ]; then
    IN_GAMING_MODE=1
fi

# --- 3.1 Memory (16 GB unified LPDDR5) ---
export APS5_GPU_ENGINE="${APS5_GPU_ENGINE:-kyty}"
export APS5_HOST_IMPORT_MIB="${APS5_HOST_IMPORT_MIB:-7168}"
export KYTY_VRAM_GC_BUDGET="${KYTY_VRAM_GC_BUDGET:-4096}"
export KYTY_VRAM_IDLE_KEEP_POOLS_MB="${KYTY_VRAM_IDLE_KEEP_POOLS_MB:-256}"
export PS5PKG_NAPS_CACHE_MIB="${PS5PKG_NAPS_CACHE_MIB:-64}"

# --- 3.2 CPU (4 cores / 8 threads Zen 2) ---
# KYTY_CPU_RESERVE_SCALE=1 reserves 1 logical processor for CP and keeps 7 for game/workers.
export KYTY_CPU_RESERVE="${KYTY_CPU_RESERVE:-cp}"
export KYTY_CPU_RESERVE_SCALE="${KYTY_CPU_RESERVE_SCALE:-1}"
export PS5PKG_DECODE_THREADS="${PS5PKG_DECODE_THREADS:-2}"
export KYTY_SHADER_PRECOMPILE_THREADS="${KYTY_SHADER_PRECOMPILE_THREADS:-2}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-2}"

# --- 3.3 GPU RDNA2, 16:10 native output, FSR & frame pacing ---
export KYTY_GPU_HOST_MODULE="${KYTY_GPU_HOST_MODULE:-libs/libAstroHybridHost.prx}"
export KYTY_GPU_WIDTH="${KYTY_GPU_WIDTH:-1280}"
export KYTY_GPU_HEIGHT="${KYTY_GPU_HEIGHT:-800}"
export KYTY_READBACK_EAGER_WRITES="${KYTY_READBACK_EAGER_WRITES:-1}"
export KYTY_READBACK_EAGER_PAGES="${KYTY_READBACK_EAGER_PAGES:-256}"
export KYTY_UPLOAD_DMA_COMPUTE="${KYTY_UPLOAD_DMA_COMPUTE:-1}"
export ASTROHYBRID_FPS_LIMIT="${FPS_OVERRIDE:-${ASTROHYBRID_FPS_LIMIT:-$DEFAULT_FPS}}"
export KYTY_GPU_PRESENT_MODE="${KYTY_GPU_PRESENT_MODE:-FIFO}"
export AMD_VULKAN_ICD="${AMD_VULKAN_ICD:-RADV}"

# Persistent RADV shader/pipeline cache surviving runtime updates.
DEFAULT_MESA_CACHE="${XDG_CACHE_HOME:-${HOME:-$ROOT}/.cache}/astro-deck/mesa_shader_cache"
export MESA_SHADER_CACHE_DIR="${MESA_SHADER_CACHE_DIR:-$DEFAULT_MESA_CACHE}"
export MESA_SHADER_CACHE_MAX_SIZE="${MESA_SHADER_CACHE_MAX_SIZE:-2G}"

if [ "$IN_GAMING_MODE" = "1" ]; then
    export KYTY_GPU_FULLSCREEN="${KYTY_GPU_FULLSCREEN:-1}"
fi

# Auto-enable FSR 3.1 upscaling if staged under Build/RunHybrid/fsr3 and not explicitly disabled.
if [ -z "${ASTROHYBRID_FSR+x}" ] && [ -f "$RUN_DIR/fsr3/libamd_fidelityfx_fsr3_vk.so" ]; then
    export ASTROHYBRID_FSR="fsr3"
fi

# Kyty shader / pipeline cache persistence.
if [ "${ASTROHYBRID_SHADER_CACHE:-1}" = "0" ]; then
    export ASTROHYBRID_CACHE_TITLE_ID=""
    export KYTY_PROGRAM_CACHE=0
    export KYTY_SHADER_PRECOMPILE=0
    export KYTY_PIPELINE_JOURNAL=0
    export KYTY_PIPELINE_LIST=0
    export KYTY_PIPELINE_LIST_PREPARE=0
else
    export ASTROHYBRID_CACHE_TITLE_ID="${ASTROHYBRID_CACHE_TITLE_ID:-PPSA21567}"
fi

# --- 3.4 Native Steam Deck controls (SDL, Xbox/Deck prompts, gyro, mic, Twin-Frog fix) ---
export APS5_PAD_TRIGGER_STATE="${APS5_PAD_TRIGGER_STATE:-1}"
export ASTROHYBRID_PAD_MOTION="${ASTROHYBRID_PAD_MOTION:-1}"
export SDL_GAMECONTROLLER_USE_BUTTON_LABELS="${SDL_GAMECONTROLLER_USE_BUTTON_LABELS:-0}"
export SDL_JOYSTICK_HIDAPI_STEAMDECK="${SDL_JOYSTICK_HIDAPI_STEAMDECK:-1}"
export SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD="${SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD:-1}"
export SDL_AUDIO_DRIVER="${SDL_AUDIO_DRIVER:-pipewire,pulseaudio}"

# Mods overlay (/app0=<root>/mods) when present (includes Xbox/Deck button prompts).
if [ -z "${APS5_PATH_OVERLAYS+x}" ] && [ -d "$ROOT/mods" ]; then
    export APS5_PATH_OVERLAYS="/app0=$ROOT/mods"
fi

# Optional /app0 image (e.g. .pkg / .zar / .ffpfsc / .exfat) from env or Build/RunHybrid/app0-image.txt.
if [ -z "${APS5_APP0_IMAGE:-}" ] && [ -f "$RUN_DIR/app0-image.txt" ]; then
    RECORDED_IMAGE="$(tr -d '\r\n' < "$RUN_DIR/app0-image.txt")"
    if [ -n "$RECORDED_IMAGE" ]; then
        export APS5_APP0_IMAGE="$RECORDED_IMAGE"
    fi
fi
if [ -n "${APS5_APP0_IMAGE:-}" ]; then
    export APS5_APP0_IMAGE
fi

resolve_game_binary() {
    if [ -n "$EXE_OVERRIDE" ]; then
        echo "$RUN_DIR/$EXE_OVERRIDE"
        return 0
    fi
    local candidates=()
    if [ "$ASTRO_DECK_NONRT" = "1" ] && [ "$ASTRO_DECK_ASPECT_1610" = "1" ]; then
        candidates+=("AstroBot-NonRT-Deck1610" "AstroBot-NonRT" "AstroBot-Deck1610" "AstroBot")
    elif [ "$ASTRO_DECK_NONRT" = "1" ]; then
        candidates+=("AstroBot-NonRT" "AstroBot")
    elif [ "$ASTRO_DECK_ASPECT_1610" = "1" ]; then
        candidates+=("AstroBot-Deck1610" "AstroBot")
    else
        candidates+=("AstroBot")
    fi
    local base_bin=""
    for cand in "${candidates[@]}"; do
        if [ -x "$RUN_DIR/$cand" ]; then
            base_bin="$RUN_DIR/$cand"
            break
        fi
    done
    if [ -z "$base_bin" ]; then
        echo "$RUN_DIR/AstroBot"
        return 0
    fi
    # Lazily generate internal resolution variant (540p/600p/720p/720p-169) when requested.
    case "$ASTRO_DECK_INTERNAL_RES" in
        540p|600p|720p|720p-169)
            local res_bin="${base_bin}-Deck${ASTRO_DECK_INTERNAL_RES}"
            if [ -x "$res_bin" ]; then
                echo "$res_bin"
                return 0
            fi
            if [ -f "$ROOT/Tools/linux/patch_game.py" ] && command -v python3 >/dev/null 2>&1; then
                if python3 "$ROOT/Tools/linux/patch_game.py" --create-res "$base_bin" "$ASTRO_DECK_INTERNAL_RES" >/dev/null 2>&1 && [ -x "$res_bin" ]; then
                    echo "$res_bin"
                    return 0
                fi
            fi
            ;;
    esac
    echo "$base_bin"
}

if [ "$MODE" = "check-env" ]; then
    echo "ASTRO_DECK_ROOT=$ROOT"
    echo "ASTRO_DECK_RUN_DIR=$RUN_DIR"
    echo "ASTRO_DECK_PROFILE=$ASTRO_DECK_PROFILE"
    echo "ASTRO_DECK_INTERNAL_RES=$ASTRO_DECK_INTERNAL_RES"
    echo "ASTRO_DECK_IN_GAMING_MODE=$IN_GAMING_MODE"
    echo "APS5_GPU_ENGINE=$APS5_GPU_ENGINE"
    echo "APS5_HOST_IMPORT_MIB=$APS5_HOST_IMPORT_MIB"
    echo "APS5_PAD_TRIGGER_STATE=$APS5_PAD_TRIGGER_STATE"
    echo "APS5_APP0_IMAGE=${APS5_APP0_IMAGE:-}"
    echo "APS5_PATH_OVERLAYS=${APS5_PATH_OVERLAYS:-}"
    echo "KYTY_GPU_HOST_MODULE=$KYTY_GPU_HOST_MODULE"
    echo "KYTY_GPU_WIDTH=$KYTY_GPU_WIDTH"
    echo "KYTY_GPU_HEIGHT=$KYTY_GPU_HEIGHT"
    echo "KYTY_GPU_FULLSCREEN=${KYTY_GPU_FULLSCREEN:-}"
    echo "KYTY_GPU_PRESENT_MODE=$KYTY_GPU_PRESENT_MODE"
    echo "KYTY_VRAM_GC_BUDGET=$KYTY_VRAM_GC_BUDGET"
    echo "KYTY_VRAM_IDLE_KEEP_POOLS_MB=$KYTY_VRAM_IDLE_KEEP_POOLS_MB"
    echo "KYTY_CPU_RESERVE=$KYTY_CPU_RESERVE"
    echo "KYTY_CPU_RESERVE_SCALE=$KYTY_CPU_RESERVE_SCALE"
    echo "KYTY_UPLOAD_DMA_COMPUTE=$KYTY_UPLOAD_DMA_COMPUTE"
    echo "PS5PKG_NAPS_CACHE_MIB=$PS5PKG_NAPS_CACHE_MIB"
    echo "PS5PKG_DECODE_THREADS=$PS5PKG_DECODE_THREADS"
    echo "AMD_VULKAN_ICD=$AMD_VULKAN_ICD"
    echo "MESA_SHADER_CACHE_DIR=$MESA_SHADER_CACHE_DIR"
    echo "ASTROHYBRID_FPS_LIMIT=$ASTROHYBRID_FPS_LIMIT"
    echo "ASTROHYBRID_FSR=${ASTROHYBRID_FSR:-}"
    echo "ASTROHYBRID_PAD_MOTION=$ASTROHYBRID_PAD_MOTION"
    echo "ASTROHYBRID_CACHE_TITLE_ID=$ASTROHYBRID_CACHE_TITLE_ID"
    echo "SDL_AUDIO_DRIVER=$SDL_AUDIO_DRIVER"
    echo "SDL_JOYSTICK_HIDAPI_STEAMDECK=$SDL_JOYSTICK_HIDAPI_STEAMDECK"
    echo "LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-}"
    exit 0
fi

start_audio_router() {
    local helper="$ROOT/Tools/linux/route-audio.py"
    [ -f "$helper" ] && command -v python3 >/dev/null 2>&1 || return 0
    if [ "${ASTRO_DECK_MIC:-1}" != "0" ]; then
        python3 "$helper" --setup-mic --quiet >/dev/null 2>&1 || true
    fi
    if [ "${ASTRO_DECK_DIRECT_AUDIO:-1}" != "0" ]; then
        local cmd=(python3 "$helper" --quiet)
        if [ -n "${ASTRO_DECK_AUDIO_SINK:-}" ]; then
            cmd+=(--sink "$ASTRO_DECK_AUDIO_SINK")
        fi
        "${cmd[@]}" >/dev/null 2>&1 &
    fi
}

enable_launch_log() {
    mkdir -p "$ROOT/Logs" 2>/dev/null || return 0
    local log_file="$ROOT/Logs/astro-deck.log"
    exec >> "$log_file" 2>&1
    echo "=== Astro-Deck launch $(date -Iseconds) (mode=$MODE gaming=$IN_GAMING_MODE DISPLAY=${DISPLAY:-} WAYLAND=${WAYLAND_DISPLAY:-}) ==="
}

launch_gui() {
    mkdir -p "$MESA_SHADER_CACHE_DIR" 2>/dev/null || true
    export DOTNET_SYSTEM_GLOBALIZATION_INVARIANT="${DOTNET_SYSTEM_GLOBALIZATION_INVARIANT:-1}"
    local ui_args=()
    if [ "$IN_GAMING_MODE" = "1" ]; then
        ui_args+=(--deck-home)
    fi
    if [ -x "$ROOT/AstroHybrid" ]; then
        cd "$ROOT"
        if [ "$MODE" = "auto" ]; then
            local rc=0
            "$ROOT/AstroHybrid" "${ui_args[@]}" "${EXTRA_ARGS[@]}" || rc=$?
            if [ "$rc" -ne 0 ]; then
                echo "astro-deck: AstroHybrid exited with code $rc; falling back to direct game launch" >&2
                return "$rc"
            fi
            exit 0
        fi
        exec "$ROOT/AstroHybrid" "${ui_args[@]}" "${EXTRA_ARGS[@]}"
    elif [ -x "$ROOT/Tools/linux/launch-gui.sh" ]; then
        cd "$ROOT"
        exec "$ROOT/Tools/linux/launch-gui.sh" "${ui_args[@]}" "${EXTRA_ARGS[@]}"
    fi
    return 1
}

launch_game() {
    mkdir -p "$MESA_SHADER_CACHE_DIR" 2>/dev/null || true
    local binary
    binary="$(resolve_game_binary)"
    if [ ! -x "$binary" ]; then
        echo "astro-deck: $binary not found. Run '$0 --setup <dump_dir|.pkg>' or launch the installer first." >&2
        exit 1
    fi
    if [ -n "${APS5_APP0_IMAGE:-}" ] && [ ! -f "$APS5_APP0_IMAGE" ]; then
        echo "astro-deck: /app0 image not found: $APS5_APP0_IMAGE (reconnect its drive or run setup again)" >&2
        exit 1
    fi
    start_audio_router
    cd "$RUN_DIR"
    exec "$binary" "${EXTRA_ARGS[@]}"
}

enable_launch_log

case "$MODE" in
    launcher)
        launch_gui || { echo "astro-deck: launcher binary not found at $ROOT/AstroHybrid" >&2; exit 1; }
        ;;
    direct)
        launch_game
        ;;
    auto)
        if [ -x "$ROOT/AstroHybrid" ]; then
            launch_gui || launch_game
        else
            launch_game
        fi
        ;;
esac
