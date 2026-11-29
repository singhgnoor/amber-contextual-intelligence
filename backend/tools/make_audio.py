"""Turn the scripted seed captures into audio with synthetic voices (one voice per role).

    OPENAI_API_KEY=... uv run python tools/make_audio.py            # all scripts in projects/alpha-l3/captures
    uv run python tools/make_audio.py --project alpha-l3 --only 02

Each segment is spoken by the voice assigned to its role, clips are joined with short pauses, and we
write <stem>.m4a plus <stem>.timeline.json (role and exact start/end of every clip). The timeline gives
the pipeline speaker roles without diarization, and the script stays the reference transcript for the
eval. No real person's voice is recorded (Track 02 rule).
"""

from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import yaml

BACKEND = Path(__file__).resolve().parents[1]
VOICES = ["onyx", "nova", "echo", "shimmer", "fable", "alloy", "sage", "coral"]
PAUSE_S = 0.45


def ffmpeg() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def wav_seconds(data: bytes) -> float:
    with wave.open(io.BytesIO(data)) as w:
        return w.getnframes() / float(w.getframerate())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="alpha-l3")
    ap.add_argument("--only", help="only scripts whose file name starts with this")
    ap.add_argument("--model", default=os.environ.get("AMBER_MODEL_TTS", "gpt-4o-mini-tts"))
    args = ap.parse_args()
    if not os.environ.get("OPENAI_API_KEY"):
        sys.exit("OPENAI_API_KEY is not set")
    from openai import OpenAI
    client = OpenAI()
    folder = BACKEND / "projects" / args.project / "captures"
    out_dir = folder / "audio"
    out_dir.mkdir(exist_ok=True)
    roles: dict[str, str] = {}
    total_chars = 0
    for script in sorted(folder.glob("*.yaml")):
        if args.only and not script.name.startswith(args.only):
            continue
        data = yaml.safe_load(script.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            parts, timeline, t = [], [], 0.0
            for i, seg in enumerate(data["segments"]):
                voice = roles.setdefault(seg["role"], VOICES[len(roles) % len(VOICES)])
                resp = client.audio.speech.create(model=args.model, voice=voice, input=seg["text"], response_format="wav",
                                                  instructions="Speak like a construction professional on a busy site, natural pace.")
                audio = resp.read()
                total_chars += len(seg["text"])
                clip = Path(tmp) / f"{i:02d}.wav"
                clip.write_bytes(audio)
                # normalise every clip to the same format so concat never fails
                norm = Path(tmp) / f"{i:02d}n.wav"
                subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(clip), "-ac", "1", "-ar", "24000", str(norm)], check=True)
                dur = wav_seconds(norm.read_bytes())
                timeline.append({"role": seg["role"], "start": round(t, 3), "end": round(t + dur, 3), "text": seg["text"]})
                parts.append(norm)
                t += dur + PAUSE_S
            silence = Path(tmp) / "pause.wav"
            subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"anullsrc=r=24000:cl=mono", "-t", str(PAUSE_S),
                            str(silence)], check=True)
            listing = Path(tmp) / "list.txt"
            listing.write_text("".join(f"file '{p}'\nfile '{silence}'\n" for p in parts), encoding="utf-8")
            target = out_dir / f"{script.stem}.m4a"
            subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c:a", "aac",
                            "-b:a", "64k", str(target)], check=True)
            (out_dir / f"{script.stem}.timeline.json").write_text(json.dumps(timeline, indent=1), encoding="utf-8")
            print(f"{target.relative_to(BACKEND)}  {t:.1f}s  {len(timeline)} segments")
    print(f"voices by role: {roles}")
    print(f"characters sent to TTS: {total_chars} (check current TTS pricing for the cost of generating the sample data)")


if __name__ == "__main__":
    main()
