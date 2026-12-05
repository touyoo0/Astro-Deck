#!/usr/bin/env python3
"""Tests for Linux PS5 .pkg / image support (ps5pkgx integration and app0-image.txt)."""

from __future__ import annotations

import importlib.util
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASTROHYBRID_PY = ROOT / "Tools" / "linux" / "astrohybrid.py"
ASTRO_DECK_SH = ROOT / "astro-deck.sh"


def load_astrohybrid():
    spec = importlib.util.spec_from_file_location("astrohybrid_pkg_test", ASTROHYBRID_PY)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class LinuxPkgSupportTests(unittest.TestCase):
    def test_is_image_source(self) -> None:
        ah = load_astrohybrid()
        for ext in (".pkg", ".PKG", ".ffpfsc", ".ffpfs", ".ffpkg", ".exfat"):
            self.assertTrue(ah.is_image_source(Path(f"/deck/game{ext}")))
        self.assertFalse(ah.is_image_source(Path("/deck/PPSA21567-app")))
        self.assertFalse(ah.is_image_source(Path("/deck/app0.zar")))

    def test_package_setup_paths_includes_metadata_param_json(self) -> None:
        ah = load_astrohybrid()
        entries = {
            "eboot.bin": (False, 1024, "eboot.bin"),
            "sce_module": (True, 0, "sce_module"),
            "sce_module/libfoo.prx": (False, 512, "sce_module/libfoo.prx"),
            "sce_module/libfoo.guest.prx": (False, 512, "sce_module/libfoo.guest.prx"),
            "sce_sys": (True, 0, "sce_sys"),
            "data": (True, 0, "data"),
            "data/big.pak": (False, 30_000_000_000, "data/big.pak"),
            "pkg_metadata/param.json": (False, 200, "pkg_metadata/param.json"),
            "args.txt": (False, 80, "args.txt"),
        }
        paths = ah.package_setup_paths(entries, [])
        self.assertIn("eboot.bin", paths)
        self.assertIn("sce_sys", paths)
        self.assertIn("sce_module/libfoo.prx", paths)
        self.assertNotIn("sce_module/libfoo.guest.prx", paths)
        self.assertIn("args.txt", paths)
        self.assertIn("pkg_metadata/param.json", paths)
        self.assertNotIn("data/big.pak", paths)

    def test_package_setup_paths_rejects_missing_game_files(self) -> None:
        ah = load_astrohybrid()
        with self.assertRaises(SystemExit) as ctx:
            ah.package_setup_paths({"pkg_metadata/param.json": (False, 10, "pkg_metadata/param.json")},
                                   ["outer PFS encrypted"])
        self.assertIn("outer PFS encrypted", str(ctx.exception))

    def test_materialize_package_moves_pkg_metadata_param_json(self) -> None:
        ah = load_astrohybrid()
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            fake_pkg = t / "game.pkg"
            fake_pkg.write_bytes(b"FAKEPKG")
            fake_tool = t / "ps5pkgx"
            fake_tool.write_text(
                f"#!{sys.executable}\n"
                "import pathlib, sys\n"
                "cmd = sys.argv[1]\n"
                "if cmd == 'l':\n"
                "    print('# image pkg')\n"
                "    print('# kind PS5 PKG')\n"
                "    print('F 16 eboot.bin')\n"
                "    print('D 0 sce_module')\n"
                "    print('F 16 sce_module/libfoo.prx')\n"
                "    print('D 0 sce_sys')\n"
                "    print('D 0 data')\n"
                "    print('F 999999 data/level.bin')\n"
                "    print('F 53 pkg_metadata/param.json')\n"
                "elif cmd == 'x':\n"
                "    out = pathlib.Path(sys.argv[3])\n"
                "    for p in sys.argv[4:]:\n"
                "        dst = out / p\n"
                "        if p == 'sce_sys':\n"
                "            dst.mkdir(parents=True, exist_ok=True)\n"
                "        else:\n"
                "            dst.parent.mkdir(parents=True, exist_ok=True)\n"
                "            if p == 'pkg_metadata/param.json':\n"
                "                dst.write_text('{\"titleId\":\"PPSA21567\",\"contentVersion\":\"01.019.000\"}')\n"
                "            else:\n"
                "                dst.write_bytes(b'DATA:' + p.encode())\n",
                encoding="utf-8",
            )
            fake_tool.chmod(fake_tool.stat().st_mode | stat.S_IXUSR)

            out = ah.materialize_package(fake_pkg, t / "PkgSource", tool=fake_tool)
            self.assertTrue((out / "eboot.bin").is_file())
            self.assertTrue((out / "sce_module" / "libfoo.prx").is_file())
            self.assertTrue((out / "sce_sys" / "param.json").is_file())
            self.assertFalse((out / "pkg_metadata").exists())
            self.assertFalse((out / "data").exists())
            param = ah.read_param(out)
            self.assertEqual(param["titleId"], "PPSA21567")

    def test_astro_deck_reads_app0_image_txt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            shutil.copy2(ASTRO_DECK_SH, stage / "astro-deck.sh")
            run_hybrid = stage / "Build" / "RunHybrid"
            run_hybrid.mkdir(parents=True)
            pkg = stage / "PPSA21567.pkg"
            pkg.write_bytes(b"PKG")
            (run_hybrid / "app0-image.txt").write_text(str(pkg) + "\n", encoding="utf-8")

            env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
            res = subprocess.run(
                ["bash", str(stage / "astro-deck.sh"), "--check-env"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            vals = dict(line.split("=", 1) for line in res.stdout.splitlines() if "=" in line)
            self.assertEqual(vals["APS5_APP0_IMAGE"], str(pkg))

    def test_linux_patches_exist_and_scripts_parse(self) -> None:
        ps5pkg_patches = list((ROOT / "Source" / "ps5pkg-linux").glob("*.patch"))
        anyps5_linux_patches = list((ROOT / "Source" / "anyps5-linux").glob("*.patch"))
        self.assertGreaterEqual(len(ps5pkg_patches), 1)
        self.assertGreaterEqual(len(anyps5_linux_patches), 2)
        for script in (ROOT / "Tools" / "linux" / "prepare-anyps5.sh",
                       ROOT / "Tools" / "linux" / "build-anyps5.sh"):
            res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()
