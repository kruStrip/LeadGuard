#!/usr/bin/env python3
"""Synthesise narration and build the Remotion timeline.

The timeline is derived from the measured audio durations, so every scene is
exactly as long as its voice-over. Re-run after editing scripts/voice.json.

Usage:
    EDGE_TTS=/path/to/edge-tts python3 scripts/build_timeline.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VOICE = ROOT / "scripts" / "voice.json"
AUDIO_DIR = ROOT / "public" / "audio"
TIMELINE = ROOT / "src" / "timeline.json"
FPS = 60


def duration(path: Path) -> float:
    out = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=nw=1:nk=1", str(path),
        ],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out)


def normalise(src: Path, dst: Path) -> None:
    """Mono 48 kHz WAV keeps the Remotion audio graph predictable."""
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error", "-i", str(src),
            "-ac", "1", "-ar", "48000", str(dst),
        ],
        check=True,
    )


def main() -> None:
    cfg = json.loads(VOICE.read_text(encoding="utf-8"))
    edge_tts = os.environ.get("EDGE_TTS") or shutil.which("edge-tts")
    if not edge_tts:
        raise SystemExit("edge-tts not found; set EDGE_TTS=/path/to/edge-tts")
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)

    scenes = []
    start = 0
    for item in cfg["scenes"]:
        mp3 = AUDIO_DIR / f"{item['id']}.mp3"
        wav = AUDIO_DIR / f"{item['id']}.wav"
        if not wav.exists() or os.environ.get("FORCE"):
            subprocess.run(
                [
                    edge_tts, "--voice", cfg["voice"], "--rate", cfg["rate"],
                    "--text", item["text"], "--write-media", str(mp3),
                ],
                check=True,
            )
            normalise(mp3, wav)
        seconds = max(item["minSeconds"], duration(wav) + item["tailPad"])
        frames = round(seconds * FPS)
        scenes.append(
            {
                "id": item["id"],
                "startFrame": start,
                "durationInFrames": frames,
                "audio": f"audio/{item['id']}.wav",
            }
        )
        start += frames

    TIMELINE.write_text(
        json.dumps({"fps": FPS, "totalFrames": start, "scenes": scenes}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    print(f"timeline: {start} frames / {start / FPS:.1f} s")
    for s in scenes:
        print(f"  {s['id']:8s} {s['durationInFrames'] / FPS:5.1f}s")


if __name__ == "__main__":
    main()
