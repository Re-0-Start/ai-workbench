"""Shared data boundaries. Only local data under the selected workspace is accepted."""

from __future__ import annotations
import hashlib, json, math, os, re, tempfile
from pathlib import Path, PureWindowsPath
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.2.0"
MAX_JSON = 8 * 1024 * 1024
BLOCKED = {
    ".ssh",
    ".gnupg",
    ".aws",
    ".azure",
    ".git",
    ".npmrc",
    ".pypirc",
    ".netrc",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "token.json",
    "cookies.sqlite",
    "cookies",
    "login data",
    "ntuser.dat",
}


class WorkError(Exception):
    def __init__(self, code, message, **context):
        super().__init__(message)
        self.code = code
        self.context = context

    def data(self):
        return {"ok": False, "error": {"code": self.code, "message": str(self), **self.context}}


def clock():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def encode(data, pretty=False):
    return json.dumps(
        data,
        ensure_ascii=False,
        allow_nan=False,
        indent=2 if pretty else None,
        separators=None if pretty else (",", ":"),
    )


def digest(data):
    return hashlib.sha256(
        json.dumps(
            data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def hashfile(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def load(raw):
    def bad(_):
        raise ValueError("Non-finite number")

    def pairs(seq):
        result = {}
        for key, value in seq:
            if key in result:
                raise ValueError("Duplicate key")
            result[key] = value
        return result

    try:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8-sig")
        if len(raw.encode("utf-8")) > MAX_JSON:
            raise ValueError("Request too large")
        result = json.loads(raw.lstrip("\ufeff"), object_pairs_hook=pairs, parse_constant=bad)
        encode(result).encode("utf-8")
        return result
    except (UnicodeError, ValueError, TypeError, RecursionError):
        raise WorkError(
            "invalid_json", "请提供有效的 UTF-8 JSON，键名唯一，数值有限，大小不超过 8 MiB。"
        ) from None


def read_json(path):
    with Path(path).open("rb") as fh:
        return load(fh.read(MAX_JSON + 1))


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".writing-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def save(path, data):
    atomic(path, encode(data, True) + "\n")


def suspicious(text):
    if re.search(
        r"(?i)(密码|密钥|秘钥|令牌|口令|凭证|api[\s_-]*key|access[\s_-]*token|client[\s_-]*secret|password|cookie|authorization)\s*(?:[=:：]|是|为)\s*\S{3,}",
        text,
    ):
        return True
    return bool(
        re.search(
            r"(?i)(?:\b(?:bearer|token|api[_-]?key|password|secret|access[_-]?key|authorization|cookie|密码|密钥)\s*(?:[:=]|\s)\s*\S{5,}|(?:gh[pousr]_|github_pat_|sk-(?:proj-)?|xox[bapr]-|AKIA)[A-Za-z0-9_-]{10,}|BEGIN [A-Z ]*PRIVATE KEY|https?://[^/\s:@]+:[^\s@]+@)",
            text,
        )
    )


def safe_message(exc):
    msg = str(exc).strip().replace("\x00", "")[:800]
    if suspicious(msg):
        return "错误信息可能含有敏感内容，已隐藏。"
    return msg or type(exc).__name__


def is_protected(p):
    return any(
        s.casefold() in BLOCKED
        or s.casefold().startswith(".env")
        or s.casefold().endswith((".pem", ".key", ".pfx", ".kdbx", ".p12"))
        for s in Path(p).parts
    )


def simple_name(value):
    return (
        isinstance(value, str)
        and 0 < len(value) <= 220
        and value not in {".", ".."}
        and not re.search(
            r'[\x00-\x1f<>:"/\\|?*]|[. ]$|(?i:^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$))', value
        )
    )


def local_path(value, roots, kind="file"):
    msg = WorkError(
        "input_path", "请使用指定工作目录内的普通本地文件或目录，禁止网络、设备、越界和敏感路径。"
    )
    try:
        s = os.fspath(value)
        if not isinstance(s, str) or not s or s.startswith(("\\\\", "//")) or "\x00" in s:
            raise msg
        win = PureWindowsPath(s)
        if (
            ":" in s[len(win.drive) :]
            or (win.drive and (os.name != "nt" or not win.root))
            or ".." in win.parts
            or is_protected(win)
        ):
            raise msg
        if any(not simple_name(v) for v in win.parts if v != win.anchor):
            raise msg
        raw = Path(s)
        p = raw if raw.is_absolute() else roots[0] / raw
        if not any(p.is_relative_to(r) for r in roots):
            raise msg
        path = p.resolve(strict=True)
        if not any(path.is_relative_to(r) and not is_protected(path.relative_to(r)) for r in roots):
            raise msg
        if not (path.is_file() if kind == "file" else path.is_dir()):
            raise msg
        return path
    except (TypeError, RuntimeError, OSError, ValueError):
        raise msg from None


def validate(value, schema, name="params", ctx=None):
    """Bounded JSON-Schema subset used by packs, including workspace formats."""
    if value is DEFERRED:
        return value
    typ = schema.get("type")
    if isinstance(typ, list):
        if not any(_is(value, t) for t in typ):
            raise WorkError("invalid_params", f"{name} 数据类型应为 {typ}")
    elif typ and not _is(value, typ):
        raise WorkError("invalid_params", f"{name} 数据类型应为 {typ}")
    if "enum" in schema and value not in schema["enum"]:
        raise WorkError("invalid_params", f"{name} 请选择 {schema['enum']}")
    if isinstance(value, str):
        if (
            not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", MAX_JSON)
            or "\x00" in value
        ):
            raise WorkError("invalid_params", f"{name} 字符长度或内容不符合要求")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            raise WorkError("invalid_params", f"{name} 格式错误")
        if ctx and schema.get("format") in ("file", "directory"):
            getattr(ctx, schema["format"])(value)
    elif type(value) in (int, float):
        if (type(value) is float and not math.isfinite(value)) or not schema.get(
            "minimum", -math.inf
        ) <= value <= schema.get("maximum", math.inf):
            raise WorkError(
                "invalid_params",
                f"{name} 数值越界，应在 {schema.get('minimum', '-∞')} 至 {schema.get('maximum', '∞')} 之间",
            )
        if value <= schema.get("exclusiveMinimum", -math.inf) or value >= schema.get(
            "exclusiveMaximum", math.inf
        ):
            raise WorkError("invalid_params", f"{name} 超过允许范围")
    elif isinstance(value, list):
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 1000000):
            raise WorkError("invalid_params", f"{name} 数组长度不符合要求")
        if schema.get("uniqueItems") and len({digest(i) for i in value}) != len(value):
            raise WorkError("invalid_params", f"{name} 项目需唯一")
        if "items" in schema:
            for idx, v in enumerate(value):
                validate(v, schema["items"], f"{name}[{idx}]", ctx)
    elif isinstance(value, dict):
        props = schema.get("properties", {})
        missing = set(schema.get("required", [])) - value.keys()
        if missing:
            raise WorkError("invalid_params", f"{name} 缺少 {', '.join(sorted(missing))}")
        if not schema.get("minProperties", 0) <= len(value) <= schema.get("maxProperties", 100000):
            raise WorkError("invalid_params", f"{name} 属性数量不符合要求")
        for k, v in value.items():
            if k in props:
                validate(v, props[k], f"{name}.{k}", ctx)
            elif schema.get("additionalProperties", False) is False:
                raise WorkError("invalid_params", f"{name} 未知参数 {k[:90]}")
            elif isinstance(schema.get("additionalProperties"), dict):
                validate(v, schema["additionalProperties"], f"{name}.{k}", ctx)
    return value


def _is(v, t):
    return type(v) in {
        "object": (dict,),
        "array": (list,),
        "integer": (int,),
        "number": (int, float),
        "boolean": (bool,),
        "string": (str,),
        "null": (type(None),),
    }.get(t, ())


def input_schema(spec):
    return {
        "type": "object",
        "properties": spec["inputs"],
        "required": spec["required"],
        "additionalProperties": False,
    }


DEFERRED = object()
