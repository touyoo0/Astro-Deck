#!/usr/bin/env python3
"""Route the game's audio to a PipeWire/Pulse sink, bypassing filter chains.

The desktop may restore an application stream into a filter sink such as
JamesDSP (virtual surround), which adds latency.  Once the game's PipeWire
client appears, disconnect its outputs from everything except the requested
sink and link them directly.  This is a no-op if the tools or ports are absent.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path


def run(command: list[str]) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None


def default_sink() -> str | None:
    result = run(["pactl", "get-default-sink"])
    if result and result.returncode == 0:
        name = result.stdout.strip()
        if name:
            return name
    result = run(["pactl", "info"])
    if result and result.returncode == 0:
        for line in result.stdout.splitlines():
            if line.startswith("Default Sink:"):
                return line.split(":", 1)[1].strip()
    return None


def output_ports(game: str) -> list[str]:
    result = run(["pw-link", "-o"])
    if result is None or result.returncode != 0:
        return []
    prefix = game + ":output_"
    return [line.strip() for line in result.stdout.splitlines() if line.strip().startswith(prefix)]


def links(game: str) -> list[tuple[str, str]] | None:
    result = run(["pw-link", "-l"])
    if result is None or result.returncode != 0:
        return None
    found: list[tuple[str, str]] = []
    source: str | None = None
    for line in result.stdout.splitlines():
        stripped = line.strip()
        if stripped.startswith("|->"):
            if source is not None:
                found.append((source, stripped[3:].strip()))
        elif stripped.startswith("|<-"):
            continue
        else:
            # Every port heading resets the source; one output can have multiple links.
            source = stripped if stripped.startswith(game + ":output_") else None
    return found


def route(sink: str, game: str) -> bool:
    # PulseAudio-only systems do not have pw-link. Do not require its ports
    # before attempting to move the stream via PulseAudio.
    moved = False
    result = run(["pactl", "list", "sink-inputs"])
    if result is not None and result.returncode == 0:
        for block in re.split(r"(?m)(?=^Sink Input #)", result.stdout):
            if f'application.name = "{game}"' not in block:
                continue
            match = re.search(r"Sink Input #(\d+)", block)
            if match:
                move = run(["pactl", "move-sink-input", match.group(1), sink])
                moved |= move is not None and move.returncode == 0

    ports = set(output_ports(game))
    if not ports:
        return moved

    wanted = {
        (f"{game}:output_FL", f"{sink}:playback_FL"),
        (f"{game}:output_FR", f"{sink}:playback_FR"),
    }
    # Leave non-stereo/unknown port layouts untouched. Never disconnect the
    # existing graph until BOTH desired stereo links have been established.
    if not {source for source, _ in wanted}.issubset(ports):
        return moved
    current = links(game)
    if current is None:
        return moved
    existing = set(current)
    added = []
    for source, target in sorted(wanted - existing):
        result = run(["pw-link", source, target])
        if result is not None and result.returncode == 0:
            added.append((source, target))

    current = links(game)
    if current is None or not wanted.issubset(set(current)):
        # Roll back links we created for channels that already had a route.
        # Do not remove a channel's only connection or a pre-existing link.
        for source, target in added:
            if any(old_source == source for old_source, _ in existing):
                run(["pw-link", "-d", source, target])
        return moved

    stereo_sources = {source for source, _ in wanted}
    for source, target in current:
        if source in stereo_sources and (source, target) not in wanted:
            run(["pw-link", "-d", source, target])
    return True


def default_source() -> str | None:
    """Find the best physical microphone source (preferring Deck internal mic over .monitor)."""
    result = run(["pactl", "get-default-source"])
    if result and result.returncode == 0:
        name = result.stdout.strip()
        if name and not name.endswith(".monitor"):
            return name
    listed = run(["pactl", "list", "short", "sources"])
    if listed and listed.returncode == 0:
        candidates: list[str] = []
        for line in listed.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            src = parts[1].strip()
            if not src or src.endswith(".monitor"):
                continue
            candidates.append(src)
        for preferred in ("acp5x", "vangogh", "sof-hda", "internal", "digital"):
            for src in candidates:
                if preferred in src.lower():
                    return src
        if candidates:
            return candidates[0]
    return None


def setup_microphone(source: str = "") -> str | None:
    """Ensure the built-in microphone is unmuted and active for Astro Bot blow mechanics."""
    chosen = source or default_source()
    if not chosen:
        return None
    run(["pactl", "set-default-source", chosen])
    run(["pactl", "set-source-mute", chosen, "0"])
    return chosen


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sink", default="", help="PipeWire sink name; default: the current default sink")
    parser.add_argument("--game", default="AstroBot", help="PipeWire client name of the game")
    parser.add_argument("--wait", type=float, default=60.0, help="seconds to wait for the game's ports")
    parser.add_argument("--setup-mic", action="store_true",
                        help="unmute and select the built-in microphone source (for Astro Bot blow mechanics)")
    parser.add_argument("--mic-source", default="", help="explicit PipeWire/Pulse audio input source name")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    if args.setup_mic:
        mic = setup_microphone(args.mic_source)
        if not args.quiet:
            if mic:
                print(f"route-audio: microphone ready ({mic})")
            else:
                print("route-audio: no physical microphone source found", file=sys.stderr)
        return 0 if mic else 1

    sink = args.sink or default_sink()
    if not sink:
        if not args.quiet:
            print("route-audio: no default sink", file=sys.stderr)
        return 1

    deadline = time.monotonic() + max(1.0, args.wait)
    while time.monotonic() < deadline:
        if route(sink, args.game):
            if not args.quiet:
                print(f"route-audio: {args.game} -> {sink}")
            return 0
        time.sleep(0.5)

    if not args.quiet:
        print(f"route-audio: {args.game} could not be routed to {sink}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
