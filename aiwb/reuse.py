"""Single-workflow, byte-checked reuse of declared deterministic renderings only."""

from __future__ import annotations
import copy
from pathlib import Path
from .base import digest, hashfile, WorkError, simple_name

# Produced files must be declared explicitly. No evaluation, live data or independent verification is reused.
FILES = {
    "flower.paint": ("image",),
    "qr.segno": ("image",),
    "qr.qrcode": ("image",),
    "visual.resize": ("image",),
    "visual.palette": ("swatches",),
    "game.level_generate": ("level", "text", "preview"),
}
MAX_BYTES = 16 * 1024**2


def key(op, params):
    if op not in FILES:
        return None
    return digest([op, params])


class VerifiedFiles:
    def __init__(self, plan, enabled):
        self.saved = {}
        self.permitted = {
            i
            for i, row in enumerate(plan["steps"], 1)
            if enabled and row.get("reuse_candidate") is not None
        }
        self.capture = {
            row["reuse_candidate"]
            for row in plan["steps"]
            if enabled and row.get("reuse_candidate") is not None
        }

    def match(self, index, op, p, ctx, build):
        if op not in FILES or (index not in self.permitted and index not in self.capture):
            return None
        try:
            stable = None
            if "src" in p:
                source = ctx.file(p["src"])
                st = source.stat()
                if st.st_size > MAX_BYTES:
                    return None
                stable = (source, st.st_mtime_ns, st.st_size, hashfile(source))
            return (op, build, key(op, p), stable)
        except (OSError, ValueError, WorkError):
            return None

    def retain(self, signature, index, ctx, result, quality):
        if not signature or index not in self.capture or quality["status"] != "no_signal":
            return
        op = signature[0]
        if op.startswith("qr.") and result.get("verified") is not True:
            return
        try:
            if signature[-1] is not None:
                src, mtime, size, h = signature[-1]
                if src.stat().st_mtime_ns != mtime or src.stat().st_size != size or hashfile(src) != h:
                    return
            products = {}
            total = 0
            for field in FILES[op]:
                file = Path(result[field])
                if (
                    not file.is_file()
                    or file.is_symlink()
                    or file.resolve().parent != ctx.output
                    or not simple_name(file.name)
                ):
                    return
                size = file.stat().st_size
                total += size
                if size <= 0 or total > MAX_BYTES:
                    return
                products[field] = (file, size, hashfile(file))
            if set(ctx.output.iterdir()) != {info[0] for info in products.values()}:
                return
            self.saved[signature] = (index, ctx.output, products, copy.deepcopy(result))
        except (KeyError, ValueError, OSError, TypeError):
            return

    def reuse(self, signature, index, ctx):
        if not signature or index not in self.permitted or signature not in self.saved:
            return None, None
        source_index, prior, files, template = self.saved[signature]
        made = []
        try:
            result = copy.deepcopy(template)
            import hashlib

            contents = {}
            for field, (file, size, checksum) in files.items():
                if file.is_symlink() or file.resolve().parent != prior or file.stat().st_size != size:
                    return None, None
                with file.open("rb") as f:
                    data = f.read(size + 1)
                if len(data) != size or hashlib.sha256(data).hexdigest() != checksum:
                    return None, None
                contents[field] = data
            for field, data in contents.items():
                file, _, checksum = files[field]
                out = ctx.out(file.name)
                with out.open("xb") as stream:
                    made.append(out)
                    stream.write(data)
                if hashfile(out) != checksum:
                    raise OSError("copy verification")
                result[field] = str(out)
            return result, source_index
        except (OSError, ValueError, WorkError):
            # Only fresh, private files created by this exact attempt can be discarded.
            for out in made:
                if out.parent == ctx.output and not out.is_symlink():
                    out.unlink(missing_ok=True)
            return None, None
