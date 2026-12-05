#!/usr/bin/env python3
"""Tests for Steam Deck hardware profiles, 16:10/internal resolution patching, and mic setup."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
ASTRO_DECK_SH = ROOT / "astro-deck.sh"
DECK_PROFILES_PY = ROOT / "Tools" / "linux" / "deck_profiles.py"
PATCH_GAME_PY = ROOT / "Tools" / "linux" / "patch_game.py"
ROUTE_AUDIO_PY = ROOT / "Tools" / "linux" / "route-audio.py"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


class SteamDeckProfileTests(unittest.TestCase):
    def test_all_deck_resolutions_are_64x8_aligned(self) -> None:
        dp = load_module("deck_profiles_test", DECK_PROFILES_PY)
        for name, (w, h) in dp.DECK_RESOLUTIONS.items():
            self.assertEqual(w % 64, 0, f"{name} width {w} not 64-aligned")
            self.assertEqual(h % 8, 0, f"{name} height {h} not 8-aligned")

    def test_profiles_json_and_oled45_env(self) -> None:
        out = subprocess.check_output(["python3", str(DECK_PROFILES_PY), "--json"], text=True)
        data = json.loads(out)
        self.assertIn("oled45", data["profiles"])
        self.assertEqual(data["profiles"]["oled45"]["fps_limit"], 45)
        self.assertEqual(data["profiles"]["oled45"]["resolution"], "600p")
        self.assertEqual(data["memoryCpuEnv"]["KYTY_CPU_RESERVE_SCALE"], "1")
        self.assertEqual(data["controlsEnv"]["ASTROHYBRID_PAD_MOTION"], "1")

    def test_astro_deck_profile_and_fsr_auto_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            shutil.copy2(ASTRO_DECK_SH, stage / "astro-deck.sh")
            fsr_so = stage / "Build" / "RunHybrid" / "fsr3" / "libamd_fidelityfx_fsr3_vk.so"
            fsr_so.parent.mkdir(parents=True)
            fsr_so.write_bytes(b"ELF")

            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
            res = subprocess.run(
                ["bash", str(stage / "astro-deck.sh"), "--profile", "oled45", "--check-env"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            vals = dict(line.split("=", 1) for line in res.stdout.splitlines() if "=" in line)
            self.assertEqual(vals["ASTRO_DECK_PROFILE"], "oled45")
            self.assertEqual(vals["ASTRO_DECK_INTERNAL_RES"], "600p")
            self.assertEqual(vals["ASTROHYBRID_FPS_LIMIT"], "45")
            self.assertEqual(vals["ASTROHYBRID_FSR"], "fsr3")

    def test_create_resolution_variant_patches_all_six_sites(self) -> None:
        pg = load_module("patch_game_deck_test", PATCH_GAME_PY)
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "AstroBot-NonRT-Deck1610"
            # Build a synthetic binary containing exact expected counts of all 6 DRS sites.
            blob = bytearray(b"\x90" * 64)
            for _name, sig_hex, expected_count, _wo, _ho in pg.INTERNAL_RES_SITES:
                sig = bytes.fromhex(sig_hex)
                for _ in range(expected_count):
                    blob += sig + b"\x00" * 16
            exe.write_bytes(blob)

            out = pg.create_resolution_variant(exe, 960, 600, "Deck600p")
            self.assertEqual(out.name, "AstroBot-NonRT-Deck1610-Deck600p")
            patched = out.read_bytes()
            self.assertIn(struct.pack("<I", 960), patched)
            self.assertIn(struct.pack("<I", 600), patched)
            # Original 1920x1080 tier width table must be completely replaced.
            self.assertNotIn(bytes.fromhex("800700008009000080090000000D0000000F0000"), patched)

    def test_route_audio_setup_mic_prefers_deck_acp5x_over_monitor(self) -> None:
        ra = load_module("route_audio_mic_test", ROUTE_AUDIO_PY)
        calls: list[list[str]] = []

        def fake_run(cmd: list[str]):
            calls.append(cmd)
            if cmd == ["pactl", "get-default-source"]:
                return subprocess.CompletedProcess(cmd, 0, "alsa_output.pci.analog.monitor\n", "")
            if cmd == ["pactl", "list", "short", "sources"]:
                return subprocess.CompletedProcess(
                    cmd, 0,
                    "1\talsa_output.pci.analog.monitor\tPipeWire\ts16le\tRUNNING\n"
                    "2\talsa_input.pci-0000_04_00.5-platform-acp5x_mach.0.HiFi__hw_acp5x_0__source\tPipeWire\ts16le\tIDLE\n",
                    "",
                )
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with mock.patch.object(ra, "run", side_effect=fake_run):
            chosen = ra.setup_microphone()
        self.assertEqual(
            chosen,
            "alsa_input.pci-0000_04_00.5-platform-acp5x_mach.0.HiFi__hw_acp5x_0__source",
        )
        self.assertIn(["pactl", "set-source-mute", chosen, "0"], calls)


if __name__ == "__main__":
    unittest.main()
