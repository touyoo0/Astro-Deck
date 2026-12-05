#!/usr/bin/env python3
"""Binary Steam shortcuts.vdf reader/writer, AppID calculator, and grid artwork installer.

Zero external dependencies; safe to run on SteamOS (Steam Deck) and any Linux desktop.
"""

from __future__ import annotations

import shutil
import struct
import zlib
from pathlib import Path
from typing import Any

TYPE_MAP = 0x00
TYPE_STRING = 0x01
TYPE_UINT32 = 0x02
TYPE_END = 0x08


def steam_shortcut_appid(exe: str, app_name: str) -> int:
    """Compute Steam's 32-bit unsigned shortcut AppID (used for grid artwork filenames)."""
    key = (exe + app_name).encode("utf-8")
    return (zlib.crc32(key) & 0xFFFFFFFF) | 0x80000000


def parse_binary_vdf(data: bytes) -> dict[str, Any]:
    """Parse a Steam binary VDF blob (e.g. shortcuts.vdf) into nested dicts."""
    if not data:
        return {}
    pos = 0
    length = len(data)

    def read_cstr() -> str:
        nonlocal pos
        end = data.find(b"\x00", pos)
        if end < 0:
            raise ValueError("unterminated string in binary VDF")
        text = data[pos:end].decode("utf-8", errors="replace")
        pos = end + 1
        return text

    def read_map() -> dict[str, Any]:
        nonlocal pos
        out: dict[str, Any] = {}
        while pos < length:
            tag = data[pos]
            pos += 1
            if tag == TYPE_END:
                break
            key = read_cstr()
            if tag == TYPE_MAP:
                out[key] = read_map()
            elif tag == TYPE_STRING:
                out[key] = read_cstr()
            elif tag == TYPE_UINT32:
                if pos + 4 > length:
                    raise ValueError("truncated uint32 in binary VDF")
                out[key] = struct.unpack_from("<I", data, pos)[0]
                pos += 4
            else:
                raise ValueError(f"unsupported binary VDF type byte: 0x{tag:02x}")
        return out

    return read_map()


def serialize_binary_vdf(obj: dict[str, Any]) -> bytes:
    """Serialize nested dicts into Steam binary VDF format."""
    buf = bytearray()

    def write_map(mapping: dict[str, Any]) -> None:
        for key, val in mapping.items():
            key_b = str(key).encode("utf-8") + b"\x00"
            if isinstance(val, dict):
                buf.append(TYPE_MAP)
                buf.extend(key_b)
                write_map(val)
            elif isinstance(val, int) and not isinstance(val, bool):
                buf.append(TYPE_UINT32)
                buf.extend(key_b)
                buf.extend(struct.pack("<I", val & 0xFFFFFFFF))
            else:
                buf.append(TYPE_STRING)
                buf.extend(key_b)
                buf.extend(str(val).encode("utf-8") + b"\x00")
        buf.append(TYPE_END)

    write_map(obj)
    return bytes(buf)


def find_steam_roots(home: Path | None = None) -> list[Path]:
    """Return existing Steam root directories on Linux / SteamOS."""
    h = home or Path.home()
    candidates = [
        h / ".local" / "share" / "Steam",
        h / ".steam" / "steam",
        h / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
    ]
    seen: set[Path] = set()
    found: list[Path] = []
    for c in candidates:
        if c.is_dir():
            resolved = c.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(resolved)
    return found


def find_userdata_dirs(steam_root: Path) -> list[Path]:
    """Return numeric Steam userdata/<account_id> directories."""
    ud = steam_root / "userdata"
    if not ud.is_dir():
        return []
    return sorted(p for p in ud.iterdir() if p.is_dir() and p.name.isdigit() and p.name != "0")


def detect_steam_language(home: Path | None = None) -> str:
    """Detect Steam UI language (fr/en/de/es/it) from registry.vdf or locale."""
    h = home or Path.home()
    mapping = {
        "french": "fr",
        "english": "en",
        "german": "de",
        "spanish": "es",
        "latam": "es",
        "italian": "it",
    }
    for reg in (h / ".steam" / "registry.vdf", h / ".local" / "share" / "Steam" / "registry.vdf"):
        if not reg.is_file():
            continue
        try:
            text = reg.read_text(encoding="utf-8", errors="ignore")
            for line in text.splitlines():
                stripped = line.strip()
                if stripped.lower().startswith('"language"'):
                    parts = stripped.split('"')
                    if len(parts) >= 4:
                        lang = mapping.get(parts[3].strip().lower())
                        if lang:
                            return lang
        except OSError:
            pass
    import os
    for env_key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = (os.environ.get(env_key) or "").lower()
        for code in ("fr", "de", "es", "it", "en"):
            if val.startswith(code):
                return code
    return "en"


def add_or_update_shortcut(
    userdata_dir: Path,
    app_name: str,
    exe_path: Path,
    start_dir: Path,
    launch_options: str = "",
    art_dir: Path | None = None,
) -> int:
    """Add or update a non-Steam shortcut in shortcuts.vdf and copy Steam grid artworks.

    Returns the computed unsigned 32-bit Steam AppID.
    """
    config_dir = userdata_dir / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    vdf_path = config_dir / "shortcuts.vdf"

    if vdf_path.is_file() and vdf_path.stat().st_size > 0:
        root = parse_binary_vdf(vdf_path.read_bytes())
    else:
        root = {"shortcuts": {}}

    shortcuts = root.get("shortcuts")
    if not isinstance(shortcuts, dict):
        shortcuts = {}
        root["shortcuts"] = shortcuts

    exe_quoted = f'"{exe_path}"'
    start_quoted = f'"{start_dir}"'
    appid = steam_shortcut_appid(exe_quoted, app_name)

    icon_dst = ""
    if art_dir is not None and art_dir.is_dir():
        grid_dir = config_dir / "grid"
        grid_dir.mkdir(parents=True, exist_ok=True)
        art_map = {
            "grid_portrait.png": f"{appid}p.png",
            "grid.png": f"{appid}.png",
            "hero.png": f"{appid}_hero.png",
            "logo.png": f"{appid}_logo.png",
            "icon.png": f"{appid}_icon.png",
        }
        for src_name, dst_name in art_map.items():
            src = art_dir / src_name
            if src.is_file():
                dst = grid_dir / dst_name
                shutil.copy2(src, dst)
                if src_name == "icon.png":
                    icon_dst = str(dst)

    # Update existing Astro Bot / Astro-Deck entry if present, otherwise append.
    existing_key = None
    for k, entry in shortcuts.items():
        if not isinstance(entry, dict):
            continue
        existing_name = str(entry.get("AppName") or entry.get("appname") or "")
        existing_exe = str(entry.get("Exe") or entry.get("exe") or "")
        if existing_name.lower() == app_name.lower() or "astro-deck.sh" in existing_exe:
            existing_key = k
            break

    if existing_key is None:
        numeric_keys = [int(k) for k in shortcuts if str(k).isdigit()]
        existing_key = str(max(numeric_keys) + 1) if numeric_keys else "0"

    shortcuts[existing_key] = {
        "appid": appid,
        "AppName": app_name,
        "Exe": exe_quoted,
        "StartDir": start_quoted,
        "icon": icon_dst,
        "ShortcutPath": "",
        "LaunchOptions": launch_options,
        "IsHidden": 0,
        "AllowDesktopConfig": 1,
        "AllowOverlay": 1,
        "OpenVR": 0,
        "Devkit": 0,
        "DevkitGameID": "",
        "DevkitOverrideAppID": 0,
        "LastPlayTime": 0,
        "FlatpakAppID": "",
        "tags": {"0": "Astro-Deck"},
    }

    tmp_path = vdf_path.with_suffix(".vdf.tmp")
    tmp_path.write_bytes(serialize_binary_vdf(root))
    tmp_path.replace(vdf_path)
    return appid
