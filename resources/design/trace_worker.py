"""Private VTracer adapter, launched with -I -S -B and a bounded RGBA payload."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

HASH = "330f5088953fcbd23567fb9d51a6819e883a11223029025c3a9594d451a658d4"
LIMIT = 4 * 1024 * 1024


def main():
    source = Path(__file__).resolve().with_name("vtracer.pyd")
    if not source.is_file() or source.is_symlink() or source.stat().st_size != 2292224:
        return 10
    with source.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != HASH:
            return 10
    width, height, options = json.loads(sys.stdin.buffer.readline(4096))
    if not (1 <= width <= 1280 and 1 <= height <= 1280):
        return 11
    length = width * height * 4
    pixels = sys.stdin.buffer.read(length + 1)
    if len(pixels) != length:
        return 11
    spec = importlib.util.spec_from_file_location("vtracer", source)
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    svg = engine.Config(**options).convert_pixels(pixels, width, height).encode("utf-8")
    if len(svg) > LIMIT or svg.count(b"<path ") > 18000:
        return 12
    sys.stdout.buffer.write(svg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
