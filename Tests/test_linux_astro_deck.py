#!/usr/bin/env python3
"""Tests for Astro-Deck SteamOS entry script and shared-library bundler."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASTRO_DECK_SH = ROOT / "astro-deck.sh"
BUNDLE_LIBS_SH = ROOT / "Tools" / "linux" / "bundle-libs.sh"


def parse_env_output(stdout: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in stdout.splitlines():
        if "=" in line:
            key, val = line.split("=", 1)
            values[key] = val
    return values


class AstroDeckEntryTests(unittest.TestCase):
    def test_shell_syntax(self) -> None:
        for script in (ASTRO_DECK_SH, BUNDLE_LIBS_SH):
            res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"{script} syntax error: {res.stderr}")

    def test_check_env_defaults_and_gaming_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            shutil.copy2(ASTRO_DECK_SH, stage / "astro-deck.sh")
            (stage / "lib").mkdir()
            (stage / "mods").mkdir()

            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "GAMESCOPE_WAYLAND_DISPLAY": "gamescope-0",
            }
            res = subprocess.run(
                ["bash", str(stage / "astro-deck.sh"), "--image", "/deck/astro.pkg", "--check-env"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            parsed = parse_env_output(res.stdout)
            self.assertEqual(parsed["ASTRO_DECK_IN_GAMING_MODE"], "1")
            self.assertEqual(parsed["ASTRO_DECK_PROFILE"], "balanced")
            self.assertEqual(parsed["ASTRO_DECK_INTERNAL_RES"], "540p")
            self.assertEqual(parsed["APS5_GPU_ENGINE"], "kyty")
            self.assertEqual(parsed["APS5_HOST_IMPORT_MIB"], "7168")
            self.assertEqual(parsed["KYTY_VRAM_GC_BUDGET"], "4096")
            self.assertEqual(parsed["KYTY_CPU_RESERVE_SCALE"], "1")
            self.assertEqual(parsed["PS5PKG_NAPS_CACHE_MIB"], "64")
            self.assertEqual(parsed["PS5PKG_DECODE_THREADS"], "2")
            self.assertEqual(parsed["APS5_PAD_TRIGGER_STATE"], "1")
            self.assertEqual(parsed["ASTROHYBRID_PAD_MOTION"], "1")
            self.assertEqual(parsed["ASTROHYBRID_FPS_LIMIT"], "40")
            self.assertEqual(parsed["KYTY_GPU_WIDTH"], "1280")
            self.assertEqual(parsed["KYTY_GPU_HEIGHT"], "800")
            self.assertEqual(parsed["KYTY_GPU_FULLSCREEN"], "1")
            self.assertEqual(parsed["KYTY_GPU_PRESENT_MODE"], "FIFO")
            self.assertEqual(parsed["AMD_VULKAN_ICD"], "RADV")
            self.assertEqual(parsed["APS5_APP0_IMAGE"], "/deck/astro.pkg")
            self.assertEqual(parsed["APS5_PATH_OVERLAYS"], f"/app0={stage / 'mods'}")
            self.assertEqual(parsed["LD_LIBRARY_PATH"], str(stage / "lib"))

    def test_env_file_does_not_override_caller(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            shutil.copy2(ASTRO_DECK_SH, stage / "astro-deck.sh")
            (stage / "astro-deck.env").write_text(
                'KYTY_GPU_WIDTH=960\nKYTY_GPU_HEIGHT="600"\nAPS5_HOST_IMPORT_MIB=6144\n',
                encoding="utf-8",
            )
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "KYTY_GPU_WIDTH": "1152",
            }
            res = subprocess.run(
                ["bash", str(stage / "astro-deck.sh"), "--check-env"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            parsed = parse_env_output(res.stdout)
            self.assertEqual(parsed["KYTY_GPU_WIDTH"], "1152")
            self.assertEqual(parsed["KYTY_GPU_HEIGHT"], "600")
            self.assertEqual(parsed["APS5_HOST_IMPORT_MIB"], "6144")

    def test_steam_runtime_ld_library_path_is_stripped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            shutil.copy2(ASTRO_DECK_SH, stage / "astro-deck.sh")
            (stage / "lib").mkdir()
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "LD_LIBRARY_PATH": "/home/deck/.local/share/Steam/ubuntu12_32/steam-runtime/lib/x86_64-linux-gnu:/opt/custom/lib",
                "LD_PRELOAD": "/home/deck/.local/share/Steam/ubuntu12_32/gameoverlayrenderer.so",
            }
            res = subprocess.run(
                ["bash", str(stage / "astro-deck.sh"), "--check-env"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            parsed = parse_env_output(res.stdout)
            self.assertNotIn("steam-runtime", parsed["LD_LIBRARY_PATH"])
            self.assertEqual(parsed["LD_LIBRARY_PATH"], f"/opt/custom/lib:{stage / 'lib'}")


if __name__ == "__main__":
    unittest.main()
