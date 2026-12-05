"""Compare frames of an animated WebP against the master it was made from.

  python3 compare.py <master.mkv> <file.webp> [--times 5,60,93.6,137]

Prints, per moment, the share of pixels that differ at all and the share that differ by more
than 2, 8 and 32 levels. A lossless encode reads all zeroes; a lossy one is judged by these
numbers rather than by eye, because an encode that moves every pixel by one level looks the same.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageChops

OUT = Path(tempfile.gettempdir()) / "frames"


def delays(path: Path) -> list[int]:
    """Each frame's duration in milliseconds, read out of the WebP container."""
    data = path.read_bytes()
    pos, found = 12, []
    while pos + 8 <= len(data):
        size = int.from_bytes(data[pos + 4:pos + 8], "little")
        if data[pos:pos + 4] == b"ANMF":
            found.append(int.from_bytes(data[pos + 8 + 12:pos + 8 + 15], "little"))
        pos += 8 + size + (1 if size % 2 else 0)
    return found


def frame_at(spans: list[int], seconds: float) -> int:
    """Which frame covers this moment, once the encoder has merged the still ones."""
    target, seen = round(seconds * 1000), 0
    for index, span in enumerate(spans):
        if seen + span > target:
            return index
        seen += span
    return max(0, len(spans) - 1)


def main() -> int:
    argv = sys.argv[1:]
    if len(argv) < 2:
        print("usage: compare.py <master.mkv> <file.webp> [--times 5,60,93.6,137]")
        return 2
    master, webp = Path(argv[0]), Path(argv[1])
    times = (
        [float(part) for part in argv[argv.index("--times") + 1].split(",")]
        if "--times" in argv
        else [5.0, 60.0, 93.6, 137.0]
    )

    spans = delays(webp)
    print(f"{webp.name}: {len(spans)} frames covering {sum(spans) / 1000:.2f}s")
    anim = Image.open(webp)
    OUT.mkdir(parents=True, exist_ok=True)
    worst = 0.0
    for seconds in times:
        still = OUT / f"master-{seconds:g}.png"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-ss", str(seconds), "-i", str(master),
             "-frames:v", "1", str(still)],
            check=True,
        )
        index = frame_at(spans, seconds)
        anim.seek(index)
        master_px = Image.open(still).convert("RGB")
        webp_px = anim.convert("RGB")
        hist = ImageChops.difference(master_px, webp_px).convert("L").histogram()
        total = sum(hist)
        shares = [sum(hist[edge + 1:]) / total for edge in (0, 2, 8, 32)]
        worst = max(worst, shares[0])
        print(
            f"{seconds:6.1f}s frame {index:4d}: any {shares[0]:.5f}  "
            f">2 {shares[1]:.5f}  >8 {shares[2]:.5f}  >32 {shares[3]:.5f}"
        )
    print("pixel-exact" if worst == 0 else f"worst case: {worst:.4f} of pixels differ")
    return 0


if __name__ == "__main__":
    sys.exit(main())
