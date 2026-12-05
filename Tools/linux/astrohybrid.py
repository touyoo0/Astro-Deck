#!/usr/bin/env python3
"""Linux setup and launch helper for the Astro Bot native port.

The stock mode converts the title with AnyPS5's own GPU stack.  Hybrid mode is
added by the Kyty bridge work; this file owns the game-folder validation,
SELF unwrapping, relinking and runtime layout so the GUI can stay thin.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "Build"
ANYPS5 = ROOT / "Tools" / "AnyPS5"
RUN = BUILD / "Run"
RUN_HYBRID = BUILD / "RunHybrid"
ELF_INPUT = BUILD / "elf-input"
PKG_SOURCE = BUILD / "PkgSource"
GAME = ROOT / "Game" / "PPSA21567-app"
TITLE_ID = "PPSA21567"
TESTED_VERSION = "01.019.000"
IMAGE_EXTENSIONS = (".pkg", ".ffpfsc", ".ffpfs", ".ffpkg", ".exfat")
APP0_IMAGE_FILE = "app0-image.txt"
DEFAULT_ARGS_TXT = (
    "-package -sequence product -mode product -odxBinary "
    "-perfDisplay false -debugDisplay false -debugInput false\n"
)


def log(message: str) -> None:
    print(message, flush=True)


def fail(message: str) -> "NoReturn":
    raise SystemExit(message)


def find_relinker() -> Path:
    for candidate in (BUILD / "anyps5-hybrid" / "core" / "relinker" / "relinker",
                      BUILD / "anyps5" / "core" / "relinker" / "relinker"):
        if candidate.is_file():
            return candidate
    fail(f"relinker not found under {BUILD}; run Tools/linux/build-anyps5.sh first")


def find_libs() -> Path:
    for libs in (BUILD / "anyps5-hybrid" / "core" / "libs" / "libs",
                 BUILD / "anyps5" / "core" / "libs" / "libs"):
        if libs.is_dir():
            return libs
    fail(f"system libraries not found under {BUILD}; run Tools/linux/build-anyps5.sh first")


def is_image_source(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_EXTENSIONS


def find_ps5pkgx() -> Path:
    env_tool = os.environ.get("ASTRO_DECK_PS5PKGX", "").strip()
    if env_tool:
        candidate = Path(env_tool).expanduser().resolve()
        if candidate.is_file():
            return candidate
        fail(f"ASTRO_DECK_PS5PKGX points to missing file: {candidate}")
    for candidate in (
        ROOT / "tools" / "ps5pkgx",
        BUILD / "anyps5-hybrid" / "3rdparty" / "ps5pkg" / "ps5pkgx",
        BUILD / "anyps5" / "3rdparty" / "ps5pkg" / "ps5pkgx",
    ):
        if candidate.is_file():
            return candidate
    which = shutil.which("ps5pkgx")
    if which:
        return Path(which)
    fail("ps5pkgx not found (expected tools/ps5pkgx or Build/anyps5-hybrid/3rdparty/ps5pkg/ps5pkgx)")


def list_package(image: Path, tool: Path | None = None) -> tuple[dict[str, tuple[bool, int]], list[str]]:
    """Run `ps5pkgx l <image>` and return (entries_by_lower_path -> (is_dir, size, orig_path), notes)."""
    ps5pkgx = tool or find_ps5pkgx()
    result = subprocess.run([str(ps5pkgx), "l", str(image)], capture_output=True, text=True)
    if result.returncode != 0:
        err = result.stderr.strip()
        if err.startswith("error: "):
            err = err[7:]
        fail(f"ps5pkgx failed on {image}: {err or f'exit code {result.returncode}'}")
    entries: dict[str, tuple[bool, int, str]] = {}
    notes: list[str] = []
    for line in result.stdout.splitlines():
        if line.startswith("# note "):
            notes.append(line[7:])
        elif len(line) > 4 and line[0] in ("D", "F") and line[1] == " ":
            parts = line[2:].split(" ", 1)
            if len(parts) != 2:
                continue
            try:
                size = int(parts[0])
            except ValueError:
                continue
            rel = parts[1].replace("\\", "/").strip("/")
            entries[rel.lower()] = (line[0] == "D", size, rel)
    return entries, notes


def package_setup_paths(entries: dict[str, tuple[bool, int, str]], notes: list[str]) -> list[str]:
    """Validate package/image layout and return the startup paths to extract."""
    if "eboot.bin" not in entries:
        why = f" ({'; '.join(notes)})" if notes else ""
        fail(f"the game files inside this package or image cannot be read{why}")
    if entries["eboot.bin"][0]:
        fail("eboot.bin is a directory in the selected package or image")
    for required_dir in ("sce_module", "sce_sys", "data"):
        info = entries.get(required_dir)
        if info is None or not info[0]:
            fail(f"the package or image is missing {required_dir}")

    paths = ["eboot.bin", "sce_sys"]
    module_count = 0
    for key, (is_dir, _size, orig) in sorted(entries.items()):
        if is_dir or not key.startswith("sce_module/"):
            continue
        if key.endswith(".prx") and not key.endswith(".guest.prx"):
            paths.append(orig)
            module_count += 1
    if module_count == 0:
        fail("no original .prx modules were found in sce_module")
    for optional in ("args.txt", "param.sfx"):
        info = entries.get(optional)
        if info is not None and not info[0]:
            paths.append(info[2])
    if "sce_sys/param.json" not in entries and "pkg_metadata/param.json" in entries:
        paths.append(entries["pkg_metadata/param.json"][2])
    return paths


def materialize_package(image: Path, output: Path, tool: Path | None = None) -> Path:
    """Extract only startup files (~260 MB) from a PS5 .pkg or image into output."""
    image = image.expanduser().resolve()
    output = output.expanduser().resolve()
    if output == image or output in image.parents:
        fail("The source package cannot be inside the generated setup directory.")
    ps5pkgx = tool or find_ps5pkgx()
    log(f"== reading package/image {image}")
    entries, notes = list_package(image, ps5pkgx)
    paths = package_setup_paths(entries, notes)
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True, exist_ok=True)
    log(f"== extracting {len(paths)} startup items into {output}")
    result = subprocess.run([str(ps5pkgx), "x", str(image), str(output), *paths],
                            capture_output=True, text=True)
    if result.returncode != 0:
        err = result.stderr.strip()
        if err.startswith("error: "):
            err = err[7:]
        fail(f"ps5pkgx extraction failed: {err or f'exit code {result.returncode}'}")
    meta_param = output / "pkg_metadata" / "param.json"
    if meta_param.is_file():
        (output / "sce_sys").mkdir(parents=True, exist_ok=True)
        shutil.move(str(meta_param), str(output / "sce_sys" / "param.json"))
    meta_dir = output / "pkg_metadata"
    if meta_dir.is_dir():
        shutil.rmtree(meta_dir)
    return output


def read_app0_image(run_dir: Path) -> Path | None:
    marker = run_dir / APP0_IMAGE_FILE
    if not marker.is_file():
        return None
    text = marker.read_text(encoding="utf-8").strip()
    return Path(text) if text else None


def host_needs_to_intel() -> bool:
    """The relinker lowers AMD-only instructions (SSE4A, CLZERO) when asked."""
    try:
        text = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return True
    for line in text.splitlines():
        if line.startswith("flags"):
            flags = set(line.split(":", 1)[1].split())
            return not {"sse4a", "clzero"}.issubset(flags)
    return True


def read_param(game: Path) -> dict:
    param = game / "sce_sys" / "param.json"
    if not param.is_file():
        fail(f"{param} is missing: this is not a decrypted PPSA21567 dump")
    try:
        data = json.loads(param.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"cannot read {param}: {exc}")
    if data.get("titleId") != TITLE_ID:
        fail(f"{param}: titleId is {data.get('titleId')!r}, expected {TITLE_ID!r}")
    return data


def validate_game(game: Path) -> dict:
    game = game.expanduser().resolve()
    if not game.is_dir():
        fail(f"game folder not found: {game}")
    for required in ("eboot.bin", "sce_module", "sce_sys"):
        if not (game / required).exists():
            fail(f"{game} has no {required}; point --game at the extracted PPSA21567-app folder")
    param = read_param(game)
    log(f"== {TITLE_ID} {param.get('contentVersion', 'unknown version')} at {game}")
    return param


def unwrap(game: Path) -> None:
    unwrap_tool = ANYPS5 / "tools" / "unwrap_self.py"
    if not unwrap_tool.is_file():
        fail(f"missing {unwrap_tool}; run Tools/linux/prepare-anyps5.sh")
    ELF_INPUT.mkdir(parents=True, exist_ok=True)
    modules = ELF_INPUT / "sce_module"
    modules.mkdir(parents=True, exist_ok=True)

    log("== unwrapping eboot.bin")
    subprocess.run([sys.executable, "-I", str(unwrap_tool), str(game / "eboot.bin"),
                    str(ELF_INPUT / "eboot.elf")], check=True)

    originals = sorted((game / "sce_module").glob("*.prx"))
    for source in originals:
        if source.name.endswith(".guest.prx"):
            continue
        target = modules / source.name
        log(f"== unwrapping sce_module/{source.name}")
        subprocess.run([sys.executable, "-I", str(unwrap_tool), str(source), str(target)],
                       check=True)


def link_or_copy(source: Path, target: Path) -> None:
    if target.is_symlink() or target.is_file():
        target.unlink(missing_ok=True)
    elif target.is_dir():
        shutil.rmtree(target)
    if source.is_dir():
        target.symlink_to(source, target_is_directory=True)
    else:
        target.symlink_to(source)


def make_app0(game: Path, run: Path) -> None:
    """Give the title an app0 that does not write converted modules into the dump."""
    game = game.resolve()
    app0 = run / "app0"
    # Never rebuild into the game source itself, even through a symlink.
    target_path = app0.resolve()
    if target_path == game or target_path in game.parents or game in target_path.parents:
        fail("The game source and generated app0 directory must not overlap.")
    if app0.is_symlink():
        app0.unlink()
    app0.mkdir(parents=True, exist_ok=True)

    entries = list(game.iterdir())
    names = {entry.name for entry in entries}
    # Entries from a previous source that no longer exist must not be read
    # from the old dump. Only remove stale symlinks owned by this layout.
    for old in app0.iterdir():
        if old.name not in names and old.is_symlink():
            old.unlink()

    for entry in entries:
        target = app0 / entry.name
        if entry.name == "sce_module":
            continue  # copied below so the relinker can write the guest modules here
        if entry.name == "sce_sys":
            if target.exists() or target.is_symlink():
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            shutil.copytree(entry, target)
            continue
        link_or_copy(entry, target)

    modules = app0 / "sce_module"
    if modules.exists() or modules.is_symlink():
        if modules.is_dir() and not modules.is_symlink():
            shutil.rmtree(modules)
        else:
            modules.unlink()
    shutil.copytree(game / "sce_module", modules)


def relink(game: Path, run: Path, hybrid: bool, image_source: Path | None = None) -> None:
    relinker = find_relinker()
    libs = find_libs()
    run.mkdir(parents=True, exist_ok=True)
    make_app0(game, run)

    args_file = run / "app0" / "args.txt"
    if not args_file.exists():
        args_file.write_text(DEFAULT_ARGS_TXT, encoding="utf-8")

    marker = run / APP0_IMAGE_FILE
    if image_source is not None:
        marker.write_text(str(image_source.resolve()) + "\n", encoding="utf-8")
        log(f"== {APP0_IMAGE_FILE}: streaming /app0 in place from {image_source.resolve()}")
    elif marker.exists():
        marker.unlink()

    target = run / "AstroBot"
    command = [str(relinker), "--registry"]
    if host_needs_to_intel():
        log("== host lacks SSE4A/CLZERO; lowering AMD-only instructions (--to-intel)")
        command.append("--to-intel")
    command += [str(ELF_INPUT / "eboot.elf"), str(target)]
    log(f"== relinking to {target}")
    subprocess.run(command, check=True)

    out_libs = run / "libs"
    out_libs.mkdir(parents=True, exist_ok=True)
    for item in libs.iterdir():
        if item.is_file() and item.suffix in (".prx", ".so"):
            shutil.copy2(item, out_libs / item.name)

    for directory in ("_sd_mem", "_trophy"):
        (run / directory).mkdir(exist_ok=True)

    if not hybrid:
        log("== stock AnyPS5 runtime laid out; pass --hybrid after the Kyty bridge is built")


def cmd_check(args: argparse.Namespace) -> int:
    source = Path(args.game).expanduser().resolve()
    if source.is_file() and is_image_source(source):
        ps5pkgx = find_ps5pkgx()
        entries, notes = list_package(source, ps5pkgx)
        package_setup_paths(entries, notes)
        log(f"== package/image ok: {source} ({len(entries)} entries)")
        log(f"== ps5pkgx:  {ps5pkgx}")
    else:
        validate_game(source)
    find_relinker()
    find_libs()
    log(f"== relinker: {find_relinker()}")
    log(f"== libs:     {find_libs()}")
    return 0


def cmd_setup(args: argparse.Namespace) -> int:
    source = Path(args.game).expanduser().resolve()
    image_source: Path | None = None
    if source.is_file() and is_image_source(source):
        image_source = source
        if args.hybrid:
            game = PKG_SOURCE.resolve()
            recorded = read_app0_image(RUN)
            if recorded is None or recorded.resolve() != image_source:
                fail("The base runtime belongs to a different or moved package/image; run 'setup' without --hybrid first.")
        else:
            game = materialize_package(image_source, PKG_SOURCE)
    else:
        game = source
    param = validate_game(game)
    if args.hybrid:
        if not (RUN / "AstroBot").is_file():
            fail("Build/Run/AstroBot is missing; run 'setup' without --hybrid first")
        linked_eboot = RUN / "app0" / "eboot.bin"
        if not linked_eboot.is_file() or linked_eboot.resolve() != (game / "eboot.bin").resolve():
            fail("The base runtime belongs to a different or moved dump; run 'setup' without --hybrid for this game folder first.")
        subprocess.run([sys.executable, str(ROOT / "Tools" / "linux" / "make-run-hybrid.py")],
                       check=True)
        subprocess.run([sys.executable, str(ROOT / "Tools" / "linux" / "patch_game.py"),
                        "--run", str(RUN_HYBRID), "--game", str(game)], check=True)
    else:
        unwrap(game)
        relink(game, RUN, False, image_source=image_source)
    log(f"== done ({param.get('contentVersion', 'unknown')})")
    return 0


def configure_hybrid_cache(env: dict[str, str]) -> None:
    """Use the patched Kyty cache title fallback when running without its loader."""
    if env.get("ASTROHYBRID_SHADER_CACHE") == "0":
        # In the hybrid there is no Kyty title metadata. An empty fallback ID
        # disables the normal persisted driver cache rather than deleting files.
        env["ASTROHYBRID_CACHE_TITLE_ID"] = ""
        env["KYTY_PROGRAM_CACHE"] = "0"
        env["KYTY_SHADER_PRECOMPILE"] = "0"
        env["KYTY_PIPELINE_JOURNAL"] = "0"
        env["KYTY_PIPELINE_LIST"] = "0"
        env["KYTY_PIPELINE_LIST_PREPARE"] = "0"
    else:
        env.setdefault("ASTROHYBRID_CACHE_TITLE_ID", TITLE_ID)


def cmd_run(args: argparse.Namespace) -> int:
    run = RUN_HYBRID if args.hybrid else RUN
    binary = run / (args.exe or "AstroBot")
    if not binary.is_file():
        fail(f"{binary} is missing; run 'astrohybrid.py setup' first")
    if args.direct_audio:
        helper = ROOT / "Tools" / "linux" / "route-audio.py"
        if helper.is_file():
            command = [sys.executable, str(helper), "--quiet"]
            if args.audio_sink:
                command += ["--sink", args.audio_sink]
            try:
                subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
            except OSError:
                pass
    env = os.environ.copy()
    # Mods: a file under mods/ replaces the game file at the same path below /app0 (as Run-AstroHybrid.bat does).
    if "APS5_PATH_OVERLAYS" not in env:
        mods = ROOT / "mods"
        if mods.is_dir():
            env["APS5_PATH_OVERLAYS"] = f"/app0={mods}"
    # Streamed /app0 package or image recorded during setup.
    if not env.get("APS5_APP0_IMAGE"):
        recorded_image = read_app0_image(run)
        if recorded_image is not None:
            if not recorded_image.is_file():
                fail(f"recorded /app0 image is missing: {recorded_image} (reconnect its drive or run setup again)")
            env["APS5_APP0_IMAGE"] = str(recorded_image)
    if args.hybrid:
        env.setdefault("APS5_GPU_ENGINE", "kyty")
        env.setdefault("APS5_HOST_IMPORT_MIB", "11264")
        env.setdefault("APS5_PAD_TRIGGER_STATE", "1")
        env.setdefault("KYTY_GPU_HOST_MODULE", "libs/libAstroHybridHost.prx")
        env.setdefault("KYTY_GPU_WIDTH", "1920")
        env.setdefault("KYTY_GPU_HEIGHT", "1080")
        # Give the Kyty command-processor thread a physical core of its own (Linux patch 0002):
        # ~+11% in Sky Garden, which is bound by that thread. KYTY_CPU_RESERVE=off (or --env) opts out.
        env.setdefault("KYTY_CPU_RESERVE", "cp")
        # int22 Astro Bot: proactively publish recurrent GPU-written pages.
        env.setdefault("KYTY_READBACK_EAGER_WRITES", "1")
        env.setdefault("KYTY_READBACK_EAGER_PAGES", "256")
        # Run Kyty's upload DMA on an async compute queue (Linux patch 0004): RADV exposes no
        # transfer-only queue, so it was off on AMD. ~+7% at 4K. KYTY_UPLOAD_DMA_COMPUTE=0 (or --env) opts out.
        env.setdefault("KYTY_UPLOAD_DMA_COMPUTE", "1")
    for name, value in args.env:
        env[name] = value
    if args.hybrid:
        configure_hybrid_cache(env)
    log(f"== launching {binary}" + (" (hybrid)" if args.hybrid else ""))
    # Negative niceness (higher priority) needs privileges; without them the game
    # still runs, just at the normal level.
    increment = {"abovenormal": -5, "high": -10}.get(args.priority)
    if increment is not None:
        try:
            os.nice(increment)
        except OSError as error:
            log(f"== could not raise priority to {args.priority} ({error}); continuing at the current level")
    os.chdir(run)
    os.execve(binary, [str(binary), *args.extra], env)


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--game", default=str(GAME), help="extracted PPSA21567-app folder")
    parser.add_argument("--hybrid", action="store_true", help="use the Kyty bridge runtime")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="validate the dump and build outputs")
    add_common(p_check)
    p_check.set_defaults(func=cmd_check)

    p_setup = sub.add_parser("setup", help="unwrap and relink the title")
    add_common(p_setup)
    p_setup.set_defaults(func=cmd_setup)

    p_run = sub.add_parser("run", help="launch the converted title")
    add_common(p_run)
    p_run.add_argument("--env", nargs=2, action="append", default=[], metavar=("NAME", "VALUE"))
    p_run.add_argument("--direct-audio", action="store_true",
                       help="route the game's stream to the default sink, bypassing filter chains")
    p_run.add_argument("--audio-sink", default="", help="PipeWire sink name for --direct-audio")
    p_run.add_argument("--exe", default="AstroBot",
                       help="runtime variant to launch (AstroBot, AstroBot-NonRT, AstroBot-Ultrawide, ...)")
    p_run.add_argument("--priority", choices=("normal", "abovenormal", "high"), default="normal",
                       help="raise the game's scheduling priority (abovenormal/high may need privileges)")
    p_run.add_argument("extra", nargs=argparse.REMAINDER)
    p_run.set_defaults(func=cmd_run)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
