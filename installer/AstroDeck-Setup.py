#!/usr/bin/env python3
"""Astro-Deck Setup — One-click Steam Deck installer (Python 3 + GTK 4 / PyGObject).

Multilingual (FR/EN/DE/ES/IT, auto-detected from Steam registry.vdf):
  Step 1: Select game source (.pkg, .zar, .exfat/.ffpfsc/.ffpfs/.ffpkg, or dump folder)
          + install directory (internal SSD or microSD card) + quick validation.
  Step 2: Download latest AstroDeck-runtime release from touyoo0/Astro-Deck,
          verify SHA-256, extract startup files (~260 MB) and relink AstroBot locally.
  Step 3: Add Astro Bot to Steam (shortcuts.vdf) with artworks (hero, grid, logo, icon)
          and Gaming Mode launch settings.

Also supports headless CLI mode (--cli --source <path> --dest <dir>) for testing/automation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.request
from pathlib import Path
from typing import Callable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from steam_shortcuts import (  # noqa: E402
    add_or_update_shortcut,
    detect_steam_language,
    find_steam_roots,
    find_userdata_dirs,
)

REPO = os.environ.get("ASTRO_DECK_REPO", "touyoo0/Astro-Deck")
RELEASES_API = os.environ.get("ASTRO_DECK_RELEASES_API", f"https://api.github.com/repos/{REPO}/releases")
ART_DIR = SCRIPT_DIR / "art" / "steam"

SUPPORTED_ARCHIVE_EXTS = (".pkg", ".ffpfsc", ".ffpfs", ".ffpkg", ".exfat", ".zar")

I18N: dict[str, dict[str, str]] = {
    "fr": {
        "title": "Astro-Deck — Installeur Steam Deck",
        "subtitle": "Installation clé-en-main d'Astro Bot pour SteamOS (Gaming Mode)",
        "step1": "1. Source du jeu & dossier d'installation",
        "source_label": "Fichier de jeu (.pkg, .zar, image) ou dossier dump :",
        "browse_file": "Choisir un fichier…",
        "browse_folder": "Choisir un dossier…",
        "dest_label": "Dossier d'installation (SSD interne ou carte microSD) :",
        "check_btn": "Vérifier la source",
        "install_btn": "Installer Astro-Deck",
        "quit_btn": "Quitter",
        "checking": "Vérification en cours…",
        "source_ok": "Source valide : {detail}",
        "source_bad": "Source invalide : {detail}",
        "step_download": "Téléchargement du runtime Astro-Deck ({pct}%)…",
        "step_query": "Recherche de la dernière release touyoo0/Astro-Deck…",
        "step_verify": "Vérification de l'empreinte SHA-256…",
        "step_extract": "Extraction du runtime Linux…",
        "step_relink": "Extraction des fichiers de démarrage et relink d'AstroBot…",
        "step_steam": "Ajout dans Steam avec les artworks Gaming Mode…",
        "done_title": "Installation terminée !",
        "done_body": "Astro Bot a été ajouté à Steam ({count} profil(s)).\nPassez en Gaming Mode et lancez Astro Bot depuis votre bibliothèque !",
        "err_title": "Erreur d'installation",
    },
    "en": {
        "title": "Astro-Deck — Steam Deck Installer",
        "subtitle": "One-click Astro Bot setup for SteamOS (Gaming Mode)",
        "step1": "1. Game Source & Install Folder",
        "source_label": "Game file (.pkg, .zar, image) or dump folder:",
        "browse_file": "Browse file…",
        "browse_folder": "Browse folder…",
        "dest_label": "Install directory (Internal SSD or microSD card):",
        "check_btn": "Check source",
        "install_btn": "Install Astro-Deck",
        "quit_btn": "Quit",
        "checking": "Checking source…",
        "source_ok": "Valid source: {detail}",
        "source_bad": "Invalid source: {detail}",
        "step_download": "Downloading Astro-Deck runtime ({pct}%)…",
        "step_query": "Checking latest touyoo0/Astro-Deck release…",
        "step_verify": "Verifying SHA-256 checksum…",
        "step_extract": "Extracting Linux runtime…",
        "step_relink": "Extracting startup files and relinking AstroBot…",
        "step_steam": "Adding to Steam with Gaming Mode artworks…",
        "done_title": "Installation complete!",
        "done_body": "Astro Bot has been added to Steam ({count} profile(s)).\nSwitch to Gaming Mode and launch Astro Bot from your library!",
        "err_title": "Installation error",
    },
    "de": {
        "title": "Astro-Deck — Steam Deck Installer",
        "subtitle": "Ein-Klick-Installation von Astro Bot für SteamOS (Gaming Mode)",
        "step1": "1. Spielquelle & Installationsordner",
        "source_label": "Spieldatei (.pkg, .zar, Image) oder Dump-Ordner:",
        "browse_file": "Datei wählen…",
        "browse_folder": "Ordner wählen…",
        "dest_label": "Installationsordner (Interne SSD oder microSD):",
        "check_btn": "Quelle prüfen",
        "install_btn": "Astro-Deck installieren",
        "quit_btn": "Beenden",
        "checking": "Prüfe Quelle…",
        "source_ok": "Gültige Quelle: {detail}",
        "source_bad": "Ungültige Quelle: {detail}",
        "step_download": "Lade Astro-Deck-Runtime herunter ({pct}%)…",
        "step_query": "Suche neueste touyoo0/Astro-Deck-Version…",
        "step_verify": "Prüfe SHA-256-Prüfsumme…",
        "step_extract": "Entpacke Linux-Runtime…",
        "step_relink": "Extrahiere Startdateien und relinke AstroBot…",
        "step_steam": "Füge zu Steam mit Gaming-Mode-Artworks hinzu…",
        "done_title": "Installation abgeschlossen!",
        "done_body": "Astro Bot wurde zu Steam hinzugefügt ({count} Profil(e)).\nWechsle in den Gaming Mode und starte Astro Bot!",
        "err_title": "Installationsfehler",
    },
    "es": {
        "title": "Astro-Deck — Instalador Steam Deck",
        "subtitle": "Instalación en un clic de Astro Bot para SteamOS (Gaming Mode)",
        "step1": "1. Origen del juego y carpeta de instalación",
        "source_label": "Archivo del juego (.pkg, .zar, imagen) o carpeta dump:",
        "browse_file": "Elegir archivo…",
        "browse_folder": "Elegir carpeta…",
        "dest_label": "Carpeta de instalación (SSD interno o tarjeta microSD):",
        "check_btn": "Verificar origen",
        "install_btn": "Instalar Astro-Deck",
        "quit_btn": "Salir",
        "checking": "Verificando origen…",
        "source_ok": "Origen válido: {detail}",
        "source_bad": "Origen inválido: {detail}",
        "step_download": "Descargando runtime de Astro-Deck ({pct}%)…",
        "step_query": "Buscando última versión de touyoo0/Astro-Deck…",
        "step_verify": "Verificando suma SHA-256…",
        "step_extract": "Extrayendo runtime de Linux…",
        "step_relink": "Extrayendo archivos iniciales y enlazando AstroBot…",
        "step_steam": "Añadiendo a Steam con portadas de Gaming Mode…",
        "done_title": "¡Instalación completada!",
        "done_body": "Astro Bot se añadió a Steam ({count} perfil(es)).\n¡Vuelve al Gaming Mode e inicia Astro Bot desde tu biblioteca!",
        "err_title": "Error de instalación",
    },
    "it": {
        "title": "Astro-Deck — Installer Steam Deck",
        "subtitle": "Installazione in un clic di Astro Bot per SteamOS (Gaming Mode)",
        "step1": "1. Sorgente gioco e cartella di installazione",
        "source_label": "File di gioco (.pkg, .zar, immagine) o cartella dump:",
        "browse_file": "Scegli file…",
        "browse_folder": "Scegli cartella…",
        "dest_label": "Cartella di installazione (SSD interno o microSD):",
        "check_btn": "Verifica sorgente",
        "install_btn": "Installa Astro-Deck",
        "quit_btn": "Esci",
        "checking": "Verifica in corso…",
        "source_ok": "Sorgente valida: {detail}",
        "source_bad": "Sorgente non valida: {detail}",
        "step_download": "Download runtime Astro-Deck ({pct}%)…",
        "step_query": "Ricerca ultima release touyoo0/Astro-Deck…",
        "step_verify": "Verifica checksum SHA-256…",
        "step_extract": "Estrazione runtime Linux…",
        "step_relink": "Estrazione file di avvio e relink di AstroBot…",
        "step_steam": "Aggiunta a Steam con artwork Gaming Mode…",
        "done_title": "Installazione completata!",
        "done_body": "Astro Bot è stato aggiunto a Steam ({count} profilo/i).\nTorna in Gaming Mode e avvia Astro Bot dalla libreria!",
        "err_title": "Errore di installazione",
    },
}


def discover_install_destinations(home: Path | None = None) -> list[Path]:
    """Return suggested install locations: Internal SSD + mounted microSD cards."""
    h = home or Path.home()
    dests = [h / "Games" / "Astro-Deck"]
    for media_root in (Path("/run/media/deck"), Path("/run/media")):
        if not media_root.is_dir():
            continue
        try:
            for entry in sorted(media_root.iterdir()):
                if entry.is_dir() and entry.name != "deck":
                    cand = entry / "Games" / "Astro-Deck"
                    if cand not in dests:
                        dests.append(cand)
        except OSError:
            pass
    return dests


def validate_source(source_path: Path) -> tuple[bool, str]:
    """Quickly validate a PS5 dump folder, .pkg, .zar, or supported image."""
    p = source_path.expanduser()
    if not p.exists():
        return False, f"path not found: {p}"
    if p.is_dir():
        for req in ("eboot.bin", "sce_module", "sce_sys"):
            if not (p / req).exists():
                return False, f"folder missing {req}"
        param = p / "sce_sys" / "param.json"
        if not param.is_file():
            return False, "missing sce_sys/param.json"
        try:
            data = json.loads(param.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return False, f"invalid param.json: {exc}"
        tid = data.get("titleId", "")
        if tid != "PPSA21567":
            return False, f"unexpected titleId {tid!r} (expected PPSA21567)"
        ver = data.get("contentVersion", "unknown")
        return True, f"Dump PPSA21567 ({ver})"

    ext = p.suffix.lower()
    if ext not in SUPPORTED_ARCHIVE_EXTS:
        return False, f"unsupported file extension {ext!r}"
    size = p.stat().st_size
    if size < 512:
        return False, "file is too small to be a valid package or image"
    with p.open("rb") as f:
        header = f.read(512)
    if ext == ".pkg":
        if header[:4] not in (b"\x7fCNT", b"\x7fFIH"):
            return False, "file does not start with PS4/PS5 PKG header (\\x7fCNT or \\x7fFIH)"
        return True, f"PS5 PKG ({size / (1024 ** 3):.2f} GiB)"
    if ext == ".exfat":
        if header[3:11] != b"EXFAT   ":
            return False, "file does not have an exFAT boot sector"
        return True, f"exFAT image ({size / (1024 ** 2):.1f} MiB)"
    if ext == ".zar":
        return True, f"ZArchive ({size / (1024 ** 3):.2f} GiB)"
    return True, f"{ext} image ({size / (1024 ** 2):.1f} MiB)"


def fetch_latest_runtime_asset(api_url: str = RELEASES_API) -> tuple[str, str, str, str]:
    """Return (tag, asset_name, download_url, sha256_url_or_digest)."""
    if api_url.startswith("file://"):
        releases = json.loads(Path(api_url[7:]).read_text(encoding="utf-8"))
    else:
        req = urllib.request.Request(
            api_url,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "Astro-Deck-Setup"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            releases = json.loads(resp.read().decode("utf-8"))
    if isinstance(releases, dict):
        releases = [releases]
    for rel in releases:
        if rel.get("prerelease") or rel.get("draft"):
            continue
        assets = rel.get("assets") or []
        tar_asset = None
        for a in assets:
            name = str(a.get("name") or "")
            if name.lower().startswith("astrodeck-runtime-") and name.lower().endswith(".tar.gz"):
                tar_asset = a
                break
        if not tar_asset:
            continue
        sha_url = ""
        want_sha = tar_asset["name"] + ".sha256"
        for a in assets:
            if a.get("name") == want_sha:
                sha_url = a.get("browser_download_url", "")
                break
        digest = str(tar_asset.get("digest") or "")
        if digest.lower().startswith("sha256:"):
            digest = digest[7:]
        return (
            str(rel.get("tag_name") or "v0.1.0"),
            str(tar_asset["name"]),
            str(tar_asset["browser_download_url"]),
            sha_url or digest,
        )
    raise RuntimeError(f"No AstroDeck-runtime release archive found at {api_url}")


def download_with_progress(url: str, dst: Path, on_pct: Callable[[int], None] | None = None) -> None:
    if url.startswith("file://"):
        shutil.copy2(Path(url[7:]), dst)
        if on_pct:
            on_pct(100)
        return
    req = urllib.request.Request(url, headers={"User-Agent": "Astro-Deck-Setup"})
    with urllib.request.urlopen(req, timeout=300) as resp, dst.open("wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        last_pct = -1
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total > 0 and on_pct:
                pct = min(100, done * 100 // total)
                if pct != last_pct:
                    last_pct = pct
                    on_pct(pct)


def verify_file_sha256(path: Path, expected_hex: str) -> None:
    expected = expected_hex.strip().split()[0].lower()
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    actual = h.hexdigest().lower()
    if actual != expected:
        raise RuntimeError(f"SHA-256 mismatch: expected {expected}, got {actual}")


def run_installation(
    source_path: Path,
    dest_dir: Path,
    strings: dict[str, str],
    on_progress: Callable[[float, str], None],
    runtime_archive: Path | None = None,
    runtime_sha256: str | None = None,
    steam_home: Path | None = None,
    skip_relink: bool = False,
) -> int:
    """Execute Steps 2 & 3 end-to-end. Returns number of Steam profiles updated."""
    ok, detail = validate_source(source_path)
    if not ok:
        raise RuntimeError(detail)

    dest_dir = dest_dir.expanduser().resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="astro-deck-setup-") as tmp:
        tmp_dir = Path(tmp)
        if runtime_archive is not None:
            archive_path = runtime_archive.expanduser().resolve()
            expected_sha = runtime_sha256
            if not expected_sha and Path(str(archive_path) + ".sha256").is_file():
                expected_sha = Path(str(archive_path) + ".sha256").read_text(encoding="utf-8").strip().split()[0]
            on_progress(0.40, strings["step_verify"])
            if expected_sha:
                verify_file_sha256(archive_path, expected_sha)
        else:
            on_progress(0.05, strings["step_query"])
            _tag, asset_name, url, sha_ref = fetch_latest_runtime_asset()
            archive_path = tmp_dir / asset_name
            download_with_progress(
                url,
                archive_path,
                on_pct=lambda pct: on_progress(0.05 + 0.45 * (pct / 100.0), strings["step_download"].format(pct=pct)),
            )
            on_progress(0.55, strings["step_verify"])
            if sha_ref.startswith("http://") or sha_ref.startswith("https://") or sha_ref.startswith("file://"):
                sha_file = tmp_dir / f"{asset_name}.sha256"
                download_with_progress(sha_ref, sha_file)
                expected_sha = sha_file.read_text(encoding="utf-8").strip().split()[0]
            else:
                expected_sha = sha_ref
            if not expected_sha:
                raise RuntimeError("Release is missing SHA-256 digest")
            verify_file_sha256(archive_path, expected_sha)

        on_progress(0.62, strings["step_extract"])
        with tarfile.open(archive_path, "r:gz") as tf:
            tf.extractall(dest_dir)

    entry_sh = dest_dir / "astro-deck.sh"
    if entry_sh.is_file():
        entry_sh.chmod(0o755)
    update_sh = dest_dir / "update.sh"
    if update_sh.is_file():
        update_sh.chmod(0o755)

    # Relink locally (extracts ~260 MB startup files for .pkg/.exfat and builds Build/RunHybrid).
    if not skip_relink:
        on_progress(0.75, strings["step_relink"])
        helper = dest_dir / "Tools" / "linux" / "astrohybrid.py"
        if helper.is_file():
            subprocess.run([sys.executable, str(helper), "setup", "--game", str(source_path.resolve())],
                           cwd=str(dest_dir), check=True)
            subprocess.run([sys.executable, str(helper), "setup", "--hybrid", "--game", str(source_path.resolve())],
                           cwd=str(dest_dir), check=True)

    # Step 3: Add to Steam shortcuts.vdf + grid artworks.
    on_progress(0.92, strings["step_steam"])
    updated_profiles = 0
    for steam_root in find_steam_roots(steam_home):
        for ud in find_userdata_dirs(steam_root):
            add_or_update_shortcut(
                userdata_dir=ud,
                app_name="Astro Bot",
                exe_path=entry_sh,
                start_dir=dest_dir,
                launch_options="",
                art_dir=ART_DIR if ART_DIR.is_dir() else None,
            )
            updated_profiles += 1

    on_progress(1.0, strings["done_title"])
    return updated_profiles


def launch_gtk4_gui(lang: str) -> int:
    import gi  # type: ignore

    gi.require_version("Gtk", "4.0")
    from gi.repository import Gio, GLib, Gtk  # type: ignore

    strings = I18N.get(lang, I18N["en"])

    class SetupApp(Gtk.Application):
        def __init__(self) -> None:
            super().__init__(application_id="io.github.touyoo0.AstroDeckSetup")

        def do_activate(self) -> None:
            win = Gtk.ApplicationWindow(application=self)
            win.set_title(strings["title"])
            win.set_default_size(760, 520)

            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            box.set_margin_top(20)
            box.set_margin_bottom(20)
            box.set_margin_start(24)
            box.set_margin_end(24)
            win.set_child(box)

            title_lbl = Gtk.Label(label=strings["title"])
            title_lbl.set_xalign(0)
            title_lbl.add_css_class("title-1")
            box.append(title_lbl)

            sub_lbl = Gtk.Label(label=strings["subtitle"])
            sub_lbl.set_xalign(0)
            box.append(sub_lbl)

            src_lbl = Gtk.Label(label=strings["source_label"])
            src_lbl.set_xalign(0)
            box.append(src_lbl)

            src_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            src_entry = Gtk.Entry()
            src_entry.set_hexpand(True)
            src_entry.set_placeholder_text("/run/media/mmcblk0p1/PPSA21567.pkg")
            src_row.append(src_entry)

            btn_file = Gtk.Button(label=strings["browse_file"])
            btn_dir = Gtk.Button(label=strings["browse_folder"])
            src_row.append(btn_file)
            src_row.append(btn_dir)
            box.append(src_row)

            def on_pick_file(_btn) -> None:
                dlg = Gtk.FileDialog()
                def cb(dialog, res):
                    try:
                        f = dialog.open_finish(res)
                        if f and f.get_path():
                            src_entry.set_text(f.get_path())
                    except Exception:
                        pass
                dlg.open(win, None, cb)

            def on_pick_dir(_btn) -> None:
                dlg = Gtk.FileDialog()
                def cb(dialog, res):
                    try:
                        f = dialog.select_folder_finish(res)
                        if f and f.get_path():
                            src_entry.set_text(f.get_path())
                    except Exception:
                        pass
                dlg.select_folder(win, None, cb)

            btn_file.connect("clicked", on_pick_file)
            btn_dir.connect("clicked", on_pick_dir)

            dst_lbl = Gtk.Label(label=strings["dest_label"])
            dst_lbl.set_xalign(0)
            box.append(dst_lbl)

            dests = discover_install_destinations()
            dst_entry = Gtk.Entry()
            dst_entry.set_text(str(dests[0]))
            box.append(dst_entry)

            status_lbl = Gtk.Label(label="")
            status_lbl.set_xalign(0)
            status_lbl.set_wrap(True)
            box.append(status_lbl)

            progress = Gtk.ProgressBar()
            progress.set_show_text(True)
            box.append(progress)

            actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            check_btn = Gtk.Button(label=strings["check_btn"])
            install_btn = Gtk.Button(label=strings["install_btn"])
            install_btn.add_css_class("suggested-action")
            quit_btn = Gtk.Button(label=strings["quit_btn"])
            actions.append(check_btn)
            actions.append(install_btn)
            actions.append(quit_btn)
            box.append(actions)

            quit_btn.connect("clicked", lambda _: win.close())

            def on_check(_btn) -> None:
                ok, detail = validate_source(Path(src_entry.get_text().strip()))
                tpl = strings["source_ok"] if ok else strings["source_bad"]
                status_lbl.set_text(tpl.format(detail=detail))

            check_btn.connect("clicked", on_check)

            def on_install(_btn) -> None:
                src_p = Path(src_entry.get_text().strip())
                dst_p = Path(dst_entry.get_text().strip())
                install_btn.set_sensitive(False)
                check_btn.set_sensitive(False)

                def report(frac: float, msg: str) -> None:
                    GLib.idle_add(progress.set_fraction, max(0.0, min(1.0, frac)))
                    GLib.idle_add(progress.set_text, msg)
                    GLib.idle_add(status_lbl.set_text, msg)

                def worker() -> None:
                    try:
                        count = run_installation(src_p, dst_p, strings, report)
                        GLib.idle_add(status_lbl.set_text, strings["done_body"].format(count=count))
                    except Exception as exc:
                        GLib.idle_add(status_lbl.set_text, f"{strings['err_title']}: {exc}")
                    finally:
                        GLib.idle_add(install_btn.set_sensitive, True)
                        GLib.idle_add(check_btn.set_sensitive, True)

                threading.Thread(target=worker, daemon=True).start()

            install_btn.connect("clicked", on_install)
            win.present()

    app = SetupApp()
    return app.run([])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Astro-Deck Steam Deck Installer")
    parser.add_argument("--lang", default="", help="UI language override (fr, en, de, es, it)")
    parser.add_argument("--cli", action="store_true", help="Run headless CLI installation")
    parser.add_argument("--source", default="", help="Game source (.pkg, .zar, image, or dump folder)")
    parser.add_argument("--dest", default="", help="Install destination folder")
    parser.add_argument("--runtime-archive", default="", help="Optional local AstroDeck-runtime-*.tar.gz")
    parser.add_argument("--skip-relink", action="store_true", help="Skip relinking step (for tests)")
    args = parser.parse_args(argv)

    lang = args.lang.lower() if args.lang.lower() in I18N else detect_steam_language()
    strings = I18N.get(lang, I18N["en"])

    if args.cli:
        if not args.source or not args.dest:
            print("error: --cli requires --source and --dest", file=sys.stderr)
            return 2
        count = run_installation(
            Path(args.source),
            Path(args.dest),
            strings,
            on_progress=lambda frac, msg: print(f"[{int(frac * 100):3d}%] {msg}", flush=True),
            runtime_archive=Path(args.runtime_archive) if args.runtime_archive else None,
            skip_relink=args.skip_relink,
        )
        print(strings["done_body"].format(count=count))
        return 0

    return launch_gtk4_gui(lang)


if __name__ == "__main__":
    raise SystemExit(main())
