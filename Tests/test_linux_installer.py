#!/usr/bin/env python3
"""Tests for Astro-Deck one-click installer, Steam shortcuts.vdf writer, and i18n."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER_DIR = ROOT / "installer"
SETUP_PY = INSTALLER_DIR / "AstroDeck-Setup.py"
SHORTCUTS_PY = INSTALLER_DIR / "steam_shortcuts.py"
BUILD_APPIMAGE_SH = INSTALLER_DIR / "build-appimage.sh"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


class AstroDeckInstallerTests(unittest.TestCase):
    def test_shell_syntax_and_artworks_present(self) -> None:
        res = subprocess.run(["bash", "-n", str(BUILD_APPIMAGE_SH)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        for art in ("hero.png", "grid.png", "grid_portrait.png", "logo.png", "icon.png"):
            p = INSTALLER_DIR / "art" / "steam" / art
            self.assertTrue(p.is_file(), f"missing artwork {p}")
            self.assertTrue(p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_binary_vdf_roundtrip_and_idempotent_shortcut(self) -> None:
        ss = load_module("steam_shortcuts_test", SHORTCUTS_PY)
        with tempfile.TemporaryDirectory() as tmp:
            ud = Path(tmp) / "12345678"
            exe = Path("/home/deck/Games/Astro-Deck/astro-deck.sh")
            start = Path("/home/deck/Games/Astro-Deck")

            appid1 = ss.add_or_update_shortcut(
                userdata_dir=ud,
                app_name="Astro Bot",
                exe_path=exe,
                start_dir=start,
                art_dir=INSTALLER_DIR / "art" / "steam",
            )
            self.assertTrue((appid1 & 0x80000000) != 0)
            vdf = ud / "config" / "shortcuts.vdf"
            parsed = ss.parse_binary_vdf(vdf.read_bytes())
            self.assertEqual(len(parsed["shortcuts"]), 1)
            self.assertEqual(parsed["shortcuts"]["0"]["AppName"], "Astro Bot")
            self.assertEqual(parsed["shortcuts"]["0"]["appid"], appid1)

            grid = ud / "config" / "grid"
            for fname in (f"{appid1}p.png", f"{appid1}.png", f"{appid1}_hero.png", f"{appid1}_logo.png", f"{appid1}_icon.png"):
                self.assertTrue((grid / fname).is_file(), f"missing grid art {fname}")

            # Calling again updates in place without duplicating
            appid2 = ss.add_or_update_shortcut(
                userdata_dir=ud,
                app_name="Astro Bot",
                exe_path=exe,
                start_dir=start,
                art_dir=INSTALLER_DIR / "art" / "steam",
            )
            self.assertEqual(appid1, appid2)
            parsed2 = ss.parse_binary_vdf(vdf.read_bytes())
            self.assertEqual(len(parsed2["shortcuts"]), 1)

    def test_detect_steam_language(self) -> None:
        ss = load_module("steam_shortcuts_lang_test", SHORTCUTS_PY)
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            reg = home / ".steam" / "registry.vdf"
            reg.parent.mkdir(parents=True)
            reg.write_text('"Registry"\n{\n\t"HKCU"\n\t{\n\t\t"Software"\n\t\t{\n\t\t\t"Valve"\n\t\t\t{\n\t\t\t\t"Steam"\n\t\t\t\t{\n\t\t\t\t\t"language"\t\t"french"\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n', encoding="utf-8")
            self.assertEqual(ss.detect_steam_language(home), "fr")

    def test_validate_source_and_end_to_end_install(self) -> None:
        setup = load_module("astro_deck_setup_test", SETUP_PY)
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            # Valid PS5 .pkg header
            pkg = t / "PPSA21567.pkg"
            pkg.write_bytes(b"\x7fCNT" + b"\x00" * 1020)
            ok, detail = setup.validate_source(pkg)
            self.assertTrue(ok, detail)

            # Invalid .pkg header
            bad_pkg = t / "broken.pkg"
            bad_pkg.write_bytes(b"NOPE" + b"\x00" * 1020)
            ok_bad, _ = setup.validate_source(bad_pkg)
            self.assertFalse(ok_bad)

            # Create mock runtime archive + .sha256
            stage = t / "stage"
            stage.mkdir()
            (stage / "astro-deck.sh").write_text("#!/bin/sh\necho deck\n", encoding="utf-8")
            (stage / "update.sh").write_text("#!/bin/sh\necho update\n", encoding="utf-8")
            tar_path = t / "AstroDeck-runtime-v0.1.0-x86_64.tar.gz"
            with tarfile.open(tar_path, "w:gz") as tf:
                tf.add(stage / "astro-deck.sh", arcname="astro-deck.sh")
                tf.add(stage / "update.sh", arcname="update.sh")
            sha_hex = hashlib.sha256(tar_path.read_bytes()).hexdigest()
            Path(str(tar_path) + ".sha256").write_text(f"{sha_hex}  {tar_path.name}\n", encoding="utf-8")

            # Mock Steam home with one userdata profile
            fake_home = t / "home"
            (fake_home / ".local" / "share" / "Steam" / "userdata" / "98765432").mkdir(parents=True)

            dest = t / "Games" / "Astro-Deck"
            progress_log: list[tuple[float, str]] = []
            profiles = setup.run_installation(
                source_path=pkg,
                dest_dir=dest,
                strings=setup.I18N["fr"],
                on_progress=lambda f, m: progress_log.append((f, m)),
                runtime_archive=tar_path,
                steam_home=fake_home,
                skip_relink=True,
            )
            self.assertEqual(profiles, 1)
            self.assertTrue((dest / "astro-deck.sh").is_file())
            self.assertTrue((dest / "update.sh").is_file())
            self.assertTrue((fake_home / ".local" / "share" / "Steam" / "userdata" / "98765432" / "config" / "shortcuts.vdf").is_file())
            self.assertEqual(progress_log[-1][0], 1.0)


if __name__ == "__main__":
    unittest.main()
