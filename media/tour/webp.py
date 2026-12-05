"""Turn a recorded master into the animated WebP that ships.

  python3 webp.py <master.mkv> <out.webp> [--fps 20] [--quality 90] [--lossless]

ffmpeg's own WebP writer stores every frame whole: two minutes of a mostly still terminal came
out at 30 MB. libwebp's animation encoder stores what changed, so the same take is a couple of
megabytes here — and it is fed frame by frame through a pipe, so nothing but one picture is ever
in memory.

The keys are burned in from the scene's manifest, the same overlay the mp4 takes used, because
the master is the clean capture.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, _webp

#: Where the take leaves its manifest and subtitle file.
SCRATCH = Path(tempfile.gettempdir()) / "spoider-tour"


def main() -> int:
    argv = sys.argv[1:]
    if len(argv) < 2:
        print("usage: webp.py <master.mkv> <out.webp> [--fps 20] [--quality 90]")
        return 2
    master, out = Path(argv[0]), Path(argv[1])
    fps = float(argv[argv.index("--fps") + 1]) if "--fps" in argv else 20.0
    quality = int(argv[argv.index("--quality") + 1]) if "--quality" in argv else 90
    lossless = "--lossless" in argv

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height", "-of", "csv=p=0:s=x", str(master)],
        capture_output=True, text=True, check=True,
    )
    width, height = (int(part) for part in probe.stdout.strip().split("x"))

    filters = [f"fps={fps}"]
    keys = SCRATCH / "keys.ass"
    if keys.exists():
        filters.insert(0, f"ass={keys}")

    feed = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", str(master), "-vf", ",".join(filters),
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE,
    )
    assert feed.stdout is not None

    # minimised: a frame that did not change is stored as "nothing changed", which is most of
    # a terminal take. kmin/kmax are gif2webp's own defaults, which differ for the two modes.
    kmin, kmax = (9, 17) if lossless else (3, 5)
    encoder = _webp.WebPAnimEncoder((width, height), 0xFF000000, 0, True, kmin, kmax, False, False)
    step = round(1000 / fps)
    frame_bytes = width * height * 3
    stamp = 0
    frames = 0
    while chunk := feed.stdout.read(frame_bytes):
        if len(chunk) < frame_bytes:
            break
        picture = Image.frombytes("RGB", (width, height), chunk)
        encoder.add(picture.getim(), stamp, lossless, quality, 100, 6)
        stamp += step
        frames += 1
        if frames % 300 == 0:
            print(f"{frames} frames, {stamp / 1000:.0f}s", file=sys.stderr)
    encoder.add(None, stamp, lossless, quality, 100, 0)
    data = encoder.assemble(b"", b"", b"")
    feed.wait(timeout=30)
    if data is None:
        print("the encoder returned nothing", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    mode = "lossless" if lossless else f"q{quality}"
    print(f"wrote {out} ({len(data) / 1e6:.2f} MB, {frames} frames at {fps:g} fps, {mode})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
