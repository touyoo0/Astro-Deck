#!/usr/bin/env python3
"""Tests for Astro-Deck auto-updater (update.sh): GitHub release check, SHA-256, atomic progress, preservation."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPDATE_SH = ROOT / "update.sh"


def make_runtime_tarball(dst: Path, files: dict[str, bytes]) -> str:
    with tempfile.TemporaryDirectory() as stage_tmp:
        stage = Path(stage_tmp)
        for rel, content in files.items():
            p = stage / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(content)
            if rel.endswith(".sh") or rel == "AstroHybrid":
                p.chmod(0o755)
        with tarfile.open(dst, "w:gz") as tf:
            for item in stage.iterdir():
                tf.add(item, arcname=item.name)
    return hashlib.sha256(dst.read_bytes()).hexdigest()


class AstroDeckUpdaterTests(unittest.TestCase):
    def test_shell_syntax(self) -> None:
        res = subprocess.run(["bash", "-n", str(UPDATE_SH)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_check_and_apply_preserves_saves_mods_pkg_and_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            install = t / "install"
            install.mkdir()
            shutil.copy2(UPDATE_SH, install / "update.sh")
            (install / "update.sh").chmod(0o755)
            (install / "build").mkdir()
            (install / "build" / "version.txt").write_text("0.1.0\n", encoding="utf-8")
            (install / "AstroHybrid").write_bytes(b"OLD_LAUNCHER")
            (install / "astro-deck.env").write_text("ASTRO_DECK_PROFILE=oled45\n", encoding="utf-8")

            # Protected user data: saves, trophies, mods, .pkg marker & dump
            save_file = install / "Build" / "RunHybrid" / "_sd_mem" / "save0.bin"
            save_file.parent.mkdir(parents=True)
            save_file.write_bytes(b"PLAYER_SAVE_DATA")
            sd_file = install / "Build" / "RunHybrid" / "_sd" / "slot.bin"
            sd_file.parent.mkdir(parents=True)
            sd_file.write_bytes(b"SD_DATA")
            trophy_file = install / "Build" / "RunHybrid" / "_trophy" / "trophies.bin"
            trophy_file.parent.mkdir(parents=True)
            trophy_file.write_bytes(b"TROPHY_DATA")
            img_marker = install / "Build" / "RunHybrid" / "app0-image.txt"
            img_marker.write_text("/run/media/mmcblk0p1/PPSA21567.pkg\n", encoding="utf-8")
            mod_file = install / "mods" / "xbox_icons.bin"
            mod_file.parent.mkdir(parents=True)
            mod_file.write_bytes(b"USER_MOD")

            # Build incoming v0.2.0 runtime archive (including hostile attempts to overwrite protected paths)
            tar_name = "AstroDeck-runtime-v0.2.0-x86_64.tar.gz"
            tar_path = t / tar_name
            sha_hex = make_runtime_tarball(tar_path, {
                "AstroHybrid": b"NEW_LAUNCHER_V020",
                "Tools/linux/new_helper.sh": b"#!/bin/sh\necho ok\n",
                # Must be skipped by protected-path guard:
                "Build/RunHybrid/_sd_mem/save0.bin": b"CORRUPTED",
                "Build/RunHybrid/_trophy/trophies.bin": b"CORRUPTED",
                "Build/RunHybrid/app0-image.txt": b"CORRUPTED",
                "mods/xbox_icons.bin": b"CORRUPTED",
                "astro-deck.env": b"CORRUPTED",
            })
            sha_path = t / f"{tar_name}.sha256"
            sha_path.write_text(f"{sha_hex}  {tar_name}\n", encoding="utf-8")

            feed = t / "releases.json"
            feed.write_text(json.dumps([
                {
                    "tag_name": "v0.3.0-rc1",
                    "prerelease": True,
                    "assets": [{"name": "AstroDeck-runtime-v0.3.0-rc1-x86_64.tar.gz", "browser_download_url": "file:///nope"}],
                },
                {
                    "tag_name": "v0.2.0",
                    "prerelease": False,
                    "body": "Phase 4 release",
                    "assets": [
                        {"name": tar_name, "browser_download_url": f"file://{tar_path}"},
                        {"name": f"{tar_name}.sha256", "browser_download_url": f"file://{sha_path}"},
                    ],
                },
            ]), encoding="utf-8")

            env = dict(os.environ)
            env["ASTRO_DECK_RELEASES_API"] = f"file://{feed}"

            # 1) --check detects v0.2.0 (skipping prerelease v0.3.0-rc1)
            chk = subprocess.run(
                ["bash", str(install / "update.sh"), "--check"],
                env=env, capture_output=True, text=True, check=True,
            )
            self.assertEqual(chk.stdout.strip(), f"available v0.2.0 {tar_name}")

            # 2) Full update applies runtime & preserves all user data
            upd = subprocess.run(
                ["bash", str(install / "update.sh")],
                env=env, capture_output=True, text=True, check=True,
            )
            self.assertIn("updated to v0.2.0", upd.stdout)
            self.assertEqual((install / "AstroHybrid").read_bytes(), b"NEW_LAUNCHER_V020")
            self.assertTrue((install / "Tools" / "linux" / "new_helper.sh").is_file())
            self.assertEqual((install / "build" / "version.txt").read_text().strip(), "0.2.0")

            progress = (install / "build" / "update.progress").read_text(encoding="utf-8").strip()
            self.assertTrue(progress.startswith("1.0 "), progress)

            # Protected files untouched
            self.assertEqual(save_file.read_bytes(), b"PLAYER_SAVE_DATA")
            self.assertEqual(sd_file.read_bytes(), b"SD_DATA")
            self.assertEqual(trophy_file.read_bytes(), b"TROPHY_DATA")
            self.assertEqual(img_marker.read_text(), "/run/media/mmcblk0p1/PPSA21567.pkg\n")
            self.assertEqual(mod_file.read_bytes(), b"USER_MOD")
            self.assertEqual((install / "astro-deck.env").read_text(), "ASTRO_DECK_PROFILE=oled45\n")

            # 3) --check now reports up-to-date
            chk2 = subprocess.run(
                ["bash", str(install / "update.sh"), "--check"],
                env=env, capture_output=True, text=True, check=True,
            )
            self.assertEqual(chk2.stdout.strip(), "up-to-date v0.2.0")

    def test_sha256_mismatch_writes_error_progress_and_aborts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            install = t / "install"
            install.mkdir()
            shutil.copy2(UPDATE_SH, install / "update.sh")
            (install / "AstroHybrid").write_bytes(b"INTACT")

            tar_path = t / "AstroDeck-runtime-v0.9.0-x86_64.tar.gz"
            make_runtime_tarball(tar_path, {"AstroHybrid": b"TAMPERED"})
            bad_sha = t / "bad.sha256"
            bad_sha.write_text("0" * 64 + "  AstroDeck-runtime-v0.9.0-x86_64.tar.gz\n", encoding="utf-8")

            res = subprocess.run(
                ["bash", str(install / "update.sh"), "--archive", str(tar_path), "--sha256", str(bad_sha)],
                capture_output=True, text=True,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertEqual((install / "AstroHybrid").read_bytes(), b"INTACT")
            progress = (install / "build" / "update.progress").read_text(encoding="utf-8").strip()
            self.assertTrue(progress.startswith("error SHA-256 checksum mismatch"), progress)


if __name__ == "__main__":
    unittest.main()
