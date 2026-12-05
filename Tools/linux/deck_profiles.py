#!/usr/bin/env python3
"""Steam Deck (Van Gogh RDNA2, 4c/8t Zen 2, 16 GB unified RAM) profiles & defaults.

Single source of truth consumed by astro-deck.sh, astrohybrid.py, patch_game.py,
and the Gaming Mode Home Screen.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from pathlib import Path

# Internal render resolutions strictly aligned to Astro Bot's 64x8 DRS requirements.
DECK_RESOLUTIONS: dict[str, tuple[int, int]] = {
    "540p": (960, 544),      # 15*64 x 68*8 — default Steam Deck performance preset
    "600p": (960, 600),      # 15*64 x 75*8 — exact 16:10 balanced preset
    "720p": (1152, 720),     # 18*64 x 90*8 — exact 16:10 quality preset
    "720p-169": (1280, 720), # 20*64 x 90*8 — exact 16:9 quality preset
}

DECK_FPS_PRESETS: tuple[int, ...] = (30, 40, 45, 60)

DECK_PROFILES: dict[str, dict[str, object]] = {
    "balanced": {
        "label": "Balanced (540p / 40 FPS)",
        "resolution": "540p",
        "fps_limit": 40,
        "present_mode": "FIFO",
        "non_rt": True,
        "aspect_1610": True,
        "fsr": "auto",
    },
    "lcd40": {
        "label": "Steam Deck LCD 40 Hz (540p / 40 FPS)",
        "resolution": "540p",
        "fps_limit": 40,
        "present_mode": "FIFO",
        "non_rt": True,
        "aspect_1610": True,
        "fsr": "auto",
    },
    "oled45": {
        "label": "Steam Deck OLED 90 Hz (600p / 45 FPS)",
        "resolution": "600p",
        "fps_limit": 45,
        "present_mode": "FIFO",
        "non_rt": True,
        "aspect_1610": True,
        "fsr": "auto",
    },
    "battery": {
        "label": "Battery Saver (540p / 30 FPS)",
        "resolution": "540p",
        "fps_limit": 30,
        "present_mode": "FIFO",
        "non_rt": True,
        "aspect_1610": True,
        "fsr": "auto",
    },
    "quality": {
        "label": "Quality (720p / 30 FPS)",
        "resolution": "720p",
        "fps_limit": 30,
        "present_mode": "FIFO",
        "non_rt": True,
        "aspect_1610": True,
        "fsr": "auto",
    },
}

# Memory & CPU defaults tuned for Steam Deck 16 GB unified LPDDR5 and 4c/8t Zen 2.
DECK_MEMORY_CPU_ENV: dict[str, str] = {
    "APS5_HOST_IMPORT_MIB": "7168",
    "KYTY_VRAM_GC_BUDGET": "4096",
    "KYTY_VRAM_IDLE_KEEP_POOLS_MB": "256",
    "PS5PKG_NAPS_CACHE_MIB": "64",
    "PS5PKG_DECODE_THREADS": "2",
    "KYTY_CPU_RESERVE": "cp",
    "KYTY_CPU_RESERVE_SCALE": "1",
    "KYTY_SHADER_PRECOMPILE_THREADS": "2",
    "OMP_NUM_THREADS": "2",
}

# Native Steam Deck controller, gyro, microphone, and Twin-Frog trigger defaults.
DECK_CONTROLS_ENV: dict[str, str] = {
    "APS5_PAD_TRIGGER_STATE": "1",
    "ASTROHYBRID_PAD_MOTION": "1",
    "SDL_GAMECONTROLLER_USE_BUTTON_LABELS": "0",
    "SDL_JOYSTICK_HIDAPI_STEAMDECK": "1",
    "SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD": "1",
    "SDL_AUDIO_DRIVER": "pipewire,pulseaudio",
}


def is_steam_deck() -> bool:
    """Return True when running on Steam Deck (Jupiter LCD / Galileo OLED)."""
    if os.environ.get("SteamDeck") == "1" or os.environ.get("ASTRO_DECK_FORCE_DECK") == "1":
        return True
    try:
        board = Path("/sys/devices/virtual/dmi/id/board_name").read_text(encoding="utf-8").strip()
        return board in ("Jupiter", "Galileo")
    except OSError:
        return False


def resolve_profile(name: str) -> dict[str, object]:
    key = (name or "balanced").strip().lower()
    if key not in DECK_PROFILES:
        valid = ", ".join(sorted(DECK_PROFILES))
        raise SystemExit(f"unknown Steam Deck profile {name!r} (valid: {valid})")
    return DECK_PROFILES[key]


def build_env_for_profile(name: str) -> dict[str, str]:
    profile = resolve_profile(name)
    env: dict[str, str] = {}
    env.update(DECK_MEMORY_CPU_ENV)
    env.update(DECK_CONTROLS_ENV)
    env["KYTY_GPU_WIDTH"] = "1280"
    env["KYTY_GPU_HEIGHT"] = "800"
    env["AMD_VULKAN_ICD"] = "RADV"
    env["MESA_SHADER_CACHE_MAX_SIZE"] = "2G"
    env["ASTROHYBRID_FPS_LIMIT"] = str(profile["fps_limit"])
    env["KYTY_GPU_PRESENT_MODE"] = str(profile["present_mode"])
    env["ASTRO_DECK_INTERNAL_RES"] = str(profile["resolution"])
    env["ASTRO_DECK_NONRT"] = "1" if profile["non_rt"] else "0"
    env["ASTRO_DECK_ASPECT_1610"] = "1" if profile["aspect_1610"] else "0"
    return env


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default="balanced", help="Steam Deck profile name")
    parser.add_argument("--shell-env", action="store_true", help="emit KEY=VALUE exports for bash")
    parser.add_argument("--json", action="store_true", help="emit full profiles catalog as JSON")
    args = parser.parse_args(argv)

    if args.json:
        print(json.dumps({
            "profiles": DECK_PROFILES,
            "resolutions": {k: {"width": w, "height": h} for k, (w, h) in DECK_RESOLUTIONS.items()},
            "fpsPresets": list(DECK_FPS_PRESETS),
            "memoryCpuEnv": DECK_MEMORY_CPU_ENV,
            "controlsEnv": DECK_CONTROLS_ENV,
        }, indent=2))
        return 0

    env = build_env_for_profile(args.profile)
    if args.shell_env:
        for k, v in env.items():
            print(f"{k}={shlex.quote(v)}")
    else:
        for k, v in env.items():
            print(f"{k}={v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
