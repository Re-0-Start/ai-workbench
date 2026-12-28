"""Read-only local artifact inventory and report summarization. Python 3.11+."""
import hashlib
import json
import re
import struct
import tomllib
from urllib.parse import quote


__all__ = ("SPECS", "run")

_INVENTORY_INPUT = {
    "type": "string", "format": "file",
    "description": "package-lock.json、requirements*.txt、Pipfile.lock、pylock.toml、uv.lock、poetry.lock、Cargo.lock 或 CycloneDX JSON",
}
_LEVELS = ["none", "note", "warning", "error"]

SPECS = {
    "defense.sbom": {
        "summary": "从本地锁文件生成软件物料清单 / lockfile to CycloneDX SBOM",
        "engine": "Python stdlib",
        "tags": ["依赖", "物料清单", "供应链", "npm", "Python", "Rust", "PURL"],
        "inputs": {"src": _INVENTORY_INPUT},
        "required": ["src"],
        "outputs": ["sbom", "components", "duplicates", "skipped", "source_format"],
        "requires": [],
        "example": {"src": "package-lock.json"},
    },
    "defense.sbom_diff": {
        "summary": "比较两个依赖清单的版本及许可声明 / SBOM diff",
        "engine": "Python stdlib",
        "tags": ["依赖变更", "版本", "许可", "diff", "CycloneDX"],
        "inputs": {"src": _INVENTORY_INPUT, "baseline": {**_INVENTORY_INPUT, "description": "旧版锁文件或 CycloneDX JSON"}},
        "required": ["src", "baseline"],
        "outputs": ["report", "added", "removed", "changed", "unchanged", "skipped", "baseline_skipped"],
        "requires": [],
        "example": {"src": "package-lock.json", "baseline": "previous/package-lock.json"},
    },
    "defense.licenses": {
        "summary": "汇总声明的许可证并核对允许列表 / declared license inventory",
        "engine": "Python stdlib",
        "tags": ["授权", "开源", "许可证", "声明", "SBOM", "license"],
        "inputs": {
            "src": {**_INVENTORY_INPUT, "description": "锁文件、CycloneDX JSON 或项目自身 package.json、Cargo.toml、pyproject.toml"},
            "allowed": {"type": "array", "items": {"type": "string", "minLength": 1, "maxLength": 160},
                        "maxItems": 128, "description": "完整声明按大小写精确匹配。省略或空数组仅清点。"},
        },
        "required": ["src"],
        "outputs": ["report", "components", "matched", "declared", "unknown", "review", "skipped"],
        "requires": [],
        "example": {"src": "package-lock.json", "allowed": ["MIT", "Apache-2.0"]},
    },
    "defense.checksum": {
        "summary": "核对文件 SHA-256、384 或 512 摘要 / verify checksum",
        "engine": "Python hashlib",
        "tags": ["校验", "散列", "哈希", "完整性", "SHA-2"],
        "inputs": {
            "src": {"type": "string", "format": "file", "description": "待核对的本地文件"},
            "expected": {"type": "string", "minLength": 64, "maxLength": 128,
                         "pattern": "^(?:[0-9a-fA-F]{64}|[0-9a-fA-F]{96}|[0-9a-fA-F]{128})$",
                         "description": "从可信来源取得的十六进制摘要，长度决定算法"},
        },
        "required": ["src", "expected"],
        "outputs": ["matched", "algorithm", "digest", "bytes"],
        "requires": [],
        "example": {"src": "abc.txt", "expected": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"},
    },
    "defense.binary_info": {
        "summary": "静态读取 PE、ELF、Mach-O 文件头与架构 / binary header metadata",
        "engine": "Python struct",
        "tags": ["架构", "位数", "字节序", "文件头", "PE", "ELF", "Mach-O"],
        "inputs": {"src": {"type": "string", "format": "file", "description": "仅读取本地文件头，支持通用 Mach-O"}},
        "required": ["src"],
        "outputs": ["format", "architectures", "bytes"],
        "requires": [],
        "example": {"src": "header.bin"},
    },
    "defense.sarif": {
        "summary": "按级别汇总已有 SARIF 结果 / SARIF 2.1.0 summary",
        "engine": "Python json",
        "tags": ["质量报告", "静态分析结果", "阈值", "SARIF"],
        "inputs": {
            "src": {"type": "string", "format": "file", "description": "内含结果的 SARIF 2.1.0 JSON"},
            "threshold": {"type": "string", "enum": _LEVELS[1:], "default": "error",
                          "description": "达到或超过此级别的有效失败记录计入 triggered"},
        },
        "required": ["src"],
        "outputs": ["report", "total", "levels", "triggered", "incomplete", "passed"],
        "requires": [],
        "example": {"src": "quality.sarif", "threshold": "warning"},
    },
    "defense.policy": {
        "summary": "汇总已有 Conftest JSON 策略结果 / policy report summary",
        "engine": "Python json",
        "tags": ["策略报告", "合规", "警告", "Conftest"],
        "inputs": {
            "src": {"type": "string", "format": "file", "description": "已生成的 Conftest JSON 数组"},
            "fail_on_warning": {"type": "boolean", "default": False, "description": "警告也使本次核对不通过"},
        },
        "required": ["src"],
        "outputs": ["report", "successes", "warnings", "failures", "exceptions", "skipped", "passed"],
        "requires": [],
        "example": {"src": "policy.json", "fail_on_warning": True},
    },
    "defense.logs": {
        "summary": "仅保留级别、HTTP 分类与行号的日志统计 / redacted log summary",
        "engine": "Python stdlib",
        "tags": ["日志", "脱敏", "分类", "JSONL", "HTTP", "统计"],
        "inputs": {"src": {"type": "string", "format": "file", "description": "UTF-8 JSONL、常见文本或访问日志"}},
        "required": ["src"],
        "outputs": ["report", "lines", "blank", "malformed", "levels", "http", "attention"],
        "requires": [],
        "example": {"src": "events.log"},
    },
}

_MIB = 1024 * 1024
_MAX_ROWS = 50_000
_MAX_POINTERS = 100


def _size(path, ceiling):
    size = path.stat().st_size
    if size > ceiling:
        raise ValueError(f"Input exceeds {ceiling // _MIB} MiB")
    return size


def _read(path):
    limit = 12 * _MIB
    _size(path, limit)
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Document exceeds 12 MiB")
    try:
        return data.decode("utf-8-sig")
    except UnicodeError:
        raise ValueError("Expected a UTF-8 text document") from None


def _pairs(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise ValueError("Duplicate JSON field")
    return obj


def _bad_constant(_):
    raise ValueError("Non-finite number")


def _json(text):
    try:
        return json.loads(text, object_pairs_hook=_pairs, parse_constant=_bad_constant)
    except (ValueError, RecursionError):
        raise ValueError("Invalid, ambiguous or deeply nested JSON") from None


def _object(value):
    if not isinstance(value, dict):
        raise ValueError("Expected an object")
    return value


def _rows(value):
    if not isinstance(value, list) or len(value) > _MAX_ROWS:
        raise ValueError("Expected an array of at most 50000 records")
    return value


def _save(ctx, name, body):
    path = ctx.out(name)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(body, stream, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2)
        stream.write("\n")
    return str(path)


def _report(ctx, name, summary, **details):
    return {**summary, "report": _save(ctx, name, {**summary, **details})}


def _license_values(value):
    """Only keep identifier-like labels or expressions, never a license text or URL."""
    if not isinstance(value, list):
        value = [value]
    labels = set()
    for item in _rows(value):
        if isinstance(item, dict):
            item = item.get("license", item)
            if isinstance(item, dict):
                item = item.get("id") or item.get("expression") or item.get("type") or item.get("name")
        if not isinstance(item, str) or len(item) > 160:
            continue
        label = item.strip()
        if label in ("NONE", "NOASSERTION") or not re.fullmatch(r"[A-Za-z0-9()+._ -]+", label):
            continue
        if re.fullmatch(r"[A-Za-z0-9()+._-]+(?:(?: (?:AND|OR|WITH) )[A-Za-z0-9()+._-]+)*", label):
            labels.add(label)
    return labels


class _Inventory:
    """A component may be installed multiple times or have conflicting declarations."""

    def __init__(self, fmt):
        self.fmt = fmt
        self.records = {}
        self.duplicates = 0
        self.skipped = 0
        self.seen = 0

    def add(self, ecosystem, name, version, licenses=None):
        self.seen += 1
        if self.seen > _MAX_ROWS:
            raise ValueError("Too many package records")
        if not isinstance(name, str) or len(name) > 214:
            self.skipped += 1
            return
        scope = {"npm": r"(?:@[A-Za-z0-9][\w.-]*/)?", "generic": r"(?:[A-Za-z0-9][\w.-]*/)?"}.get(ecosystem, "")
        project = self.fmt in ("package.json", "cargo.toml", "pyproject.toml")
        pinned = isinstance(version, str) and re.fullmatch(r"[vV]?[0-9][0-9A-Za-z+_.!-]{0,126}", version)
        if not re.fullmatch(scope + r"[A-Za-z0-9][\w.-]*", name, re.ASCII) or not (pinned or project):
            self.skipped += 1
            return
        if ecosystem == "pypi":
            name = re.sub("[-_.]+", "-", name).lower()
        key = ecosystem, name, version if pinned else None
        if key in self.records:
            self.duplicates += 1
        self.records.setdefault(key, set()).update(_license_values(licenses))

    def summary(self):
        return {"components": len(self.records), "duplicates": self.duplicates,
                "skipped": self.skipped, "source_format": self.fmt}


def _npm_lock(doc):
    version = doc.get("lockfileVersion")
    if type(version) is not int or version not in (1, 2, 3):
        raise ValueError("Expected npm lockfileVersion 1, 2 or 3")
    result = _Inventory("npm")
    if version == 1:
        pending = list(_object(doc.get("dependencies")).items())
        while pending:
            name, info = pending.pop()
            info = _object(info)
            result.add("npm", name, info.get("version"), info.get("license"))
            pending.extend(_object(info.get("dependencies", {})).items())
    else:
        for location, info in _object(doc.get("packages")).items():
            if not location:
                continue
            info = _object(info)
            name = info.get("name") or location.rsplit("node_modules/", 1)[-1]
            result.add("npm", name, None if info.get("link") else info.get("version"), info.get("license"))
    return result


def _requirements(text):
    result = _Inventory("requirements")
    for line in re.sub(r"\\\r?\n", " ", text).splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        pin = re.split(r"\s--hash(?:=|\s)", line.partition(";")[0], maxsplit=1)[0].strip()
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)(?:\[[\w., -]+\])?\s*==\s*(\S+)", pin)
        result.add("pypi", *(match.groups() if match else (None, None)))
    return result


def _cyclonedx(doc):
    if doc.get("specVersion") not in ("1.4", "1.5", "1.6", "1.7"):
        raise ValueError("Expected CycloneDX JSON 1.4 to 1.7")
    result = _Inventory("cyclonedx")
    pending = list(_rows(doc.get("components")))
    while pending:
        item = _object(pending.pop())
        pending.extend(_rows(item.get("components", [])))
        purl = item.get("purl", "")
        kind = re.match(r"pkg:(npm|cargo|pypi)/", purl) if isinstance(purl, str) else None
        ecosystem = kind.group(1) if kind else "generic"
        name, group = item.get("name"), item.get("group")
        if group:
            name = f"{group}/{name}" if isinstance(group, str) and isinstance(name, str) else None
        result.add(ecosystem, name, item.get("version"), item.get("licenses"))
    return result


def _inventory(path, projects=False):
    name, text = path.name.lower(), _read(path)
    if name.startswith("requirements") and name.endswith((".txt", ".in")):
        return _requirements(text)
    if name in ("uv.lock", "poetry.lock", "cargo.lock") or name.endswith(".toml"):
        try:
            doc = tomllib.loads(text)
        except (ValueError, RecursionError):
            raise ValueError("Invalid or deeply nested TOML") from None
        if name in ("uv.lock", "poetry.lock", "cargo.lock") or re.fullmatch(r"pylock(?:\.[\w.-]+)?\.toml", name):
            result = _Inventory(name.split(".")[0])
            ecosystem = "cargo" if name == "cargo.lock" else "pypi"
            for item in _rows(doc.get("packages" if name.endswith(".toml") else "package")):
                item = _object(item)
                result.add(ecosystem, item.get("name"), item.get("version"), item.get("license"))
            return result
        if projects and name in ("pyproject.toml", "cargo.toml"):
            cargo = name == "cargo.toml"
            metadata = _object(doc.get("package" if cargo else "project"))
            result = _Inventory(name)
            result.add("cargo" if cargo else "pypi", metadata.get("name"), metadata.get("version"), metadata.get("license"))
            return result
        raise ValueError("Unsupported TOML manifest")
    doc = _object(_json(text))
    if doc.get("bomFormat") == "CycloneDX":
        return _cyclonedx(doc)
    if "lockfileVersion" in doc:
        return _npm_lock(doc)
    if name == "pipfile.lock":
        result = _Inventory("pipfile")
        for section in ("default", "develop"):
            entries = doc.get(section) if section == "default" else doc.get(section, {})
            for package, item in _object(entries).items():
                item = _object(item)
                v = item.get("version")
                result.add("pypi", package, v[2:] if isinstance(v, str) and v.startswith("==") else None,
                           item.get("license"))
        return result
    if projects and name == "package.json":
        result = _Inventory("package.json")
        result.add("npm", doc.get("name"), doc.get("version"), doc.get("license", doc.get("licenses")))
        return result
    raise ValueError("Unsupported inventory format")


def _sbom(p, ctx):
    inventory = _inventory(ctx.file(p["src"]))
    components = []
    for (ecosystem, name, version), labels in sorted(inventory.records.items()):
        group, _, leaf = name.rpartition("/")
        purl = f"pkg:{ecosystem}/{quote(name, safe='/')}@{quote(version, safe='')}"
        component = {"type": "library", "name": leaf, "version": version, "purl": purl, "bom-ref": purl}
        if group:
            component["group"] = group
        if labels:
            component["licenses"] = [{"license": {"name": label}} for label in sorted(labels)]
        components.append(component)
    bom = {"bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1, "components": components}
    return {**inventory.summary(), "sbom": _save(ctx, "inventory.cdx.json", bom)}


def _licenses(p, ctx):
    inventory = _inventory(ctx.file(p["src"]), projects=True)
    allowed = set(p.get("allowed", []))
    counts = dict.fromkeys(("matched", "declared", "unknown", "review"), 0)
    records = []
    for (ecosystem, name, version), labels in sorted(inventory.records.items()):
        if not labels:
            state = "unknown"
        elif len(labels) > 1:
            state = "review"
        elif not allowed:
            state = "declared"
        else:
            state = "matched" if labels <= allowed else "review"
        counts[state] += 1
        records.append({"ecosystem": ecosystem, "name": name, "version": version,
                        "licenses": sorted(labels), "status": state})
    summary = {**inventory.summary(), **counts}
    body = {"summary": summary, "components": records}
    return {**summary, "report": _save(ctx, "licenses.json", body)}


def _index(inventory):
    groups = {}
    for (ecosystem, name, version), labels in sorted(inventory.records.items()):
        groups.setdefault((ecosystem, name), []).append({"version": version, "licenses": sorted(labels)})
    return groups


def _diff(p, ctx):
    previous = _inventory(ctx.file(p["baseline"]))
    current = _inventory(ctx.file(p["src"]))
    old, new = _index(previous), _index(current)
    changes = {"added": [], "removed": [], "changed": []}
    unchanged = 0
    for key in sorted(old.keys() | new.keys()):
        if old.get(key) == new.get(key):
            unchanged += 1
            continue
        tag = "added" if key not in old else "removed" if key not in new else "changed"
        changes[tag].append({"ecosystem": key[0], "name": key[1],
                             "before": old.get(key, []), "after": new.get(key, [])})
    summary = {"unchanged": unchanged, "skipped": current.skipped, "baseline_skipped": previous.skipped,
               **{tag: len(rows) for tag, rows in changes.items()}}
    return {**summary, "report": _save(ctx, "changes.json", {"summary": summary, **changes})}


def _checksum(p, ctx):
    expected = p["expected"]
    algorithms = {64: "sha256", 96: "sha384", 128: "sha512"}
    if not isinstance(expected, str) or len(expected) not in algorithms or not re.fullmatch("[a-fA-F0-9]+", expected):
        raise ValueError("Expected a hexadecimal SHA-256, SHA-384 or SHA-512 digest")
    algorithm = algorithms[len(expected)]
    digest = hashlib.new(algorithm)
    path = ctx.file(p["src"])
    size = _size(path, 8192 * _MIB)
    if size >= _MIB and getattr(ctx, "store", None) is not None:
        from aiwb.optimize import calibrate, file_hash
        method = calibrate(ctx.store)["selected"]
        actual, count = file_hash(path, algorithm, method)
        return {"algorithm": algorithm, "digest": actual, "bytes": count, "matched": actual == expected.lower()}
    count = 0
    with path.open("rb") as stream:
        while data := stream.read(_MIB):
            count += len(data)
            if count > size:
                raise ValueError("File grew during hashing")
            digest.update(data)
    if count != size:
        raise ValueError("File shrank during hashing")
    actual = digest.hexdigest()
    return {"algorithm": algorithm, "digest": actual, "bytes": count, "matched": actual == expected.lower()}


_CPUS = {
    "PE": {0x14C: "x86", 0x8664: "x86_64", 0x1C0: "arm", 0x1C4: "armv7", 0xAA64: "arm64",
           0xA641: "arm64ec", 0xA64E: "arm64x", 0x200: "ia64", 0x5064: "riscv64"},
    "ELF": {3: "x86", 8: "mips", 20: "ppc", 21: "ppc64", 22: "s390", 40: "arm", 43: "sparc64",
            50: "ia64", 62: "x86_64", 183: "arm64", 243: "riscv", 258: "loongarch"},
    "Mach-O": {7: "x86", 0x1000007: "x86_64", 12: "arm", 0x100000C: "arm64", 0x200000C: "arm64_32",
               18: "ppc", 0x1000012: "ppc64"},
}


def _arch(fmt, machine, bits, order, kind):
    return {"cpu": _CPUS[fmt].get(machine, "unknown"), "machine": machine, "bits": bits,
            "endian": "little" if order == "<" else "big", "kind": kind}


def _chunk(stream, offset, count, end):
    if offset < 0 or offset + count > end:
        raise ValueError("Header extends beyond the file or architecture slice")
    stream.seek(offset)
    data = stream.read(count)
    if len(data) != count:
        raise ValueError("Incomplete header")
    return data


def _pe(stream, size):
    offset = struct.unpack("<I", _chunk(stream, 60, 4, size))[0]
    header = _chunk(stream, offset, 26, size)
    sig, cpu, sections, optional, flags, magic = struct.unpack("<4sHH12xHHH", header)
    bits = {0x010B: 32, 0x020B: 64}.get(magic)
    if offset < 64 or sig != b"PE\0\0" or not bits or optional < (96 if bits == 32 else 112):
        raise ValueError("Unsupported or malformed PE image header")
    if not 1 <= sections <= 96 or offset + 24 + optional + 40 * sections > size:
        raise ValueError("Invalid PE section table")
    kind = "dll" if flags & 0x2000 else "executable" if flags & 2 else "image"
    return {**_arch("PE", cpu, bits, "<", kind), "sections": sections}


def _elf(stream, size):
    ident = _chunk(stream, 0, 16, size)
    bits, order = {1: 32, 2: 64}.get(ident[4]), {1: "<", 2: ">"}.get(ident[5])
    if not bits or not order or ident[6] != 1:
        raise ValueError("Invalid ELF identification")
    fmt = order + ("HHIIIIIHHHHHH" if bits == 32 else "HHIQQQIHHHHHH")
    head = _chunk(stream, 16, struct.calcsize(fmt), size)
    kind, cpu, version, _, _, _, _, length, *_ = struct.unpack(fmt, head)
    if version != 1 or not len(head) + 16 <= length <= size:
        raise ValueError("Invalid ELF header version or size")
    label = {1: "relocatable", 2: "executable", 3: "shared_or_pie", 4: "core"}.get(kind, "unknown")
    return {**_arch("ELF", cpu, bits, order, label), "os_abi": ident[7]}


def _mach(stream, offset, length):
    magic = _chunk(stream, offset, 4, offset + length)
    encoding = {b"\xce\xfa\xed\xfe": ("<", 32), b"\xfe\xed\xfa\xce": (">", 32),
                b"\xcf\xfa\xed\xfe": ("<", 64), b"\xfe\xed\xfa\xcf": (">", 64)}
    if magic not in encoding:
        raise ValueError("Expected a PE, ELF or Mach-O header")
    order, bits = encoding[magic]
    n = 32 if bits == 64 else 28
    header = _chunk(stream, offset, n, offset + length)
    cpu, _, kind, count, total = struct.unpack_from(order + "5I", header, 4)
    if total + n > length or count * 8 > total:
        raise ValueError("Invalid Mach-O load command size")
    label = {1: "object", 2: "executable", 4: "core", 6: "dylib", 8: "bundle"}.get(kind, "other")
    return {**_arch("Mach-O", cpu, bits, order, label), "load_commands": count}


def _universal(stream, size, magic):
    count = struct.unpack(">I", _chunk(stream, 4, 4, size))[0]
    if not 1 <= count <= 64:
        raise ValueError("Expected 1 to 64 Mach-O slices")
    fmt = ">IIQQII" if magic[-1] == 0xBF else ">IIIII"
    unit = struct.calcsize(fmt)
    table = _chunk(stream, 8, unit * count, size)
    slices, architectures = [], []
    for cpu, _, offset, length, *_ in struct.iter_unpack(fmt, table):
        if offset < 8 + len(table) or offset + length > size:
            raise ValueError("Mach-O slice out of bounds")
        if any(offset < end and offset + length > start for start, end in slices):
            raise ValueError("Overlapping Mach-O slices")
        slices.append((offset, offset + length))
        arch = _mach(stream, offset, length)
        if arch["machine"] != cpu:
            raise ValueError("Mach-O slice disagrees with architecture table")
        architectures.append(arch)
    return architectures


def _binary_info(p, ctx):
    path = ctx.file(p["src"])
    size = _size(path, 8192 * _MIB)
    with path.open("rb") as stream:
        magic = _chunk(stream, 0, 4, size)
        if magic[:2] == b"MZ":
            fmt, arch = "PE", [_pe(stream, size)]
        elif magic == b"\x7fELF":
            fmt, arch = "ELF", [_elf(stream, size)]
        elif magic in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
            fmt, arch = "Mach-O", _universal(stream, size, magic)
        else:
            fmt, arch = "Mach-O", [_mach(stream, 0, size)]
    return {"format": fmt, "architectures": arch, "bytes": size}


def _rule_id(ref, ids):
    index = ref.get("index", -1)
    name = ref.get("id")
    if type(index) is not int or not -1 <= index < len(ids) or (name is not None and not isinstance(name, str)):
        raise ValueError("Invalid SARIF rule reference")
    if index != -1:
        if name is not None and name != ids[index]:
            raise ValueError("Inconsistent SARIF rule reference")
        return ids[index]
    return name


def _sarif_defaults(run):
    """Collect run-local driver rule levels and invocation-specific overrides."""
    driver = _object(_object(run.get("tool")).get("driver"))
    if not isinstance(driver.get("name"), str) or not driver["name"]:
        raise ValueError("Missing SARIF driver")
    ids, defaults, overrides = [], {}, []
    for rule in _rows(driver.get("rules", [])):
        name = _object(rule).get("id")
        if not isinstance(name, str) or not name or name in defaults:
            raise ValueError("Invalid or duplicate SARIF rule identifier")
        ids.append(name)
        defaults[name] = _object(rule.get("defaultConfiguration", {})).get("level", "warning")
    incomplete = run.get("results") is None or bool(run.get("externalPropertyFileReferences"))
    for invocation in _rows(run.get("invocations", [])):
        if _object(invocation).get("executionSuccessful") is not True:
            incomplete = True
        for key in ("toolExecutionNotifications", "toolConfigurationNotifications"):
            if any(_object(n).get("level") == "error" for n in _rows(invocation.get(key, []))):
                incomplete = True
        levels = {}
        for item in _rows(invocation.get("ruleConfigurationOverrides", [])):
            ref = _object(_object(item).get("descriptor"))
            if ref.get("toolComponent"):
                incomplete = True
                continue
            name = _rule_id(ref, ids)
            configuration = _object(item.get("configuration"))
            if name and "level" in configuration:
                levels[name] = configuration["level"]
        overrides.append(levels)
    return ids, defaults, overrides, incomplete


def _sarif_level(row, ids, defaults, overrides):
    if "level" in row:
        return row["level"]
    if row.get("kind", "fail") != "fail":
        return "none"
    rule = _object(row.get("rule", {}))
    if rule.get("toolComponent"):
        raise ValueError("An explicit SARIF level is required for extension rules")
    ref = {"id": rule.get("id", row.get("ruleId")), "index": rule.get("index", row.get("ruleIndex", -1))}
    name = _rule_id(ref, ids)
    index = _object(row.get("provenance", {})).get("invocationIndex", -1)
    if type(index) is not int or not -1 <= index < len(overrides):
        raise ValueError("Invalid SARIF invocation reference")
    if index >= 0 and name in overrides[index]:
        return overrides[index][name]
    return defaults.get(name, "warning")


def _sarif(p, ctx):
    doc = _object(_json(_read(ctx.file(p["src"]))))
    threshold = p.get("threshold", "error")
    if doc.get("version") != "2.1.0" or "runs" not in doc or threshold not in _LEVELS[1:]:
        raise ValueError("Expected SARIF 2.1.0 with a note, warning or error threshold")
    runs = [] if doc["runs"] is None else _rows(doc["runs"])
    incomplete = not runs
    levels = dict.fromkeys(_LEVELS, 0)
    excluded = dict.fromkeys(("absent", "suppressed", "non_failure"), 0)
    total = triggered = 0
    attention = []
    for index, run in enumerate(runs, 1):
        run = _object(run)
        ids, defaults, overrides, partial = _sarif_defaults(run)
        incomplete |= partial
        results = [] if run.get("results") is None else _rows(run["results"])
        for position, row in enumerate(results, 1):
            total += 1
            if total > _MAX_ROWS:
                raise ValueError("Too many SARIF results")
            row = _object(row)
            _object(row.get("message"))
            kind, level = row.get("kind", "fail"), _sarif_level(row, ids, defaults, overrides)
            if kind not in ("notApplicable", "pass", "fail", "review", "open", "informational") or level not in _LEVELS:
                raise ValueError("Invalid SARIF result kind or level")
            if (kind == "fail" and level == "none") or (kind != "fail" and level != "none"):
                raise ValueError("Inconsistent SARIF result kind and level")
            suppressed = any(_object(item).get("status") == "accepted"
                             for item in _rows(row.get("suppressions", [])))
            if row.get("baselineState") == "absent":
                excluded["absent"] += 1
            elif suppressed:
                excluded["suppressed"] += 1
            elif kind != "fail":
                excluded["non_failure"] += 1
            else:
                levels[level] += 1
                if _LEVELS.index(level) >= _LEVELS.index(threshold):
                    triggered += 1
                    if len(attention) < _MAX_POINTERS:
                        attention.append({"run": index, "result": position, "level": level})
    summary = {"total": total, "levels": levels, "triggered": triggered, "incomplete": incomplete,
               "passed": not incomplete and not triggered}
    return _report(ctx, "sarif-summary.json", summary, runs=len(runs), excluded=excluded,
                   threshold=threshold, attention=attention)


def _policy(p, ctx):
    entries = _rows(_json(_read(ctx.file(p["src"]))))
    strict = p.get("fail_on_warning", False)
    categories = ("warnings", "failures", "exceptions", "skipped")
    counts = dict.fromkeys(("successes", *categories), 0)
    attention = []
    for index, item in enumerate(entries, 1):
        successes = _object(item).get("successes")
        if type(successes) is not int or not 0 <= successes <= 1_000_000_000:
            raise ValueError("Expected a non-negative Conftest success count")
        counts["successes"] += successes
        group = {}
        for key in categories:
            findings = _rows(item.get(key, []))
            if any(not isinstance(finding, dict) for finding in findings):
                raise ValueError("Expected Conftest result objects")
            group[key] = len(findings)
            counts[key] += len(findings)
        if any(group.values()) and len(attention) < _MAX_POINTERS:
            attention.append({"group": index, **group})
    tested = counts["successes"] + counts["failures"] + counts["warnings"]
    passed = tested > 0 and not counts["failures"] and not (strict and counts["warnings"])
    return _report(ctx, "policy-summary.json", {**counts, "passed": passed}, groups=len(entries),
                   fail_on_warning=strict, attention=attention)


_LOG_LEVELS = {
    "trace": "trace", "debug": "debug", "info": "info", "notice": "info",
    "warn": "warning", "warning": "warning", "err": "error", "error": "error",
    "fatal": "critical", "crit": "critical", "critical": "critical", "panic": "critical",
}


_ACCESS_STATUS = re.compile(r'(?i)\bHTTP/\d(?:\.\d)?"\s+([1-5][0-9]{2})\b')
_STATUS_FIELD = re.compile(r"(?i)\b(?:status(?:_code)?|http_status)[=:]\s*([1-5][0-9]{2})\b")
_LEVEL_WORD = re.compile(r"(?i)\b(trace|debug|info|notice|warn(?:ing)?|err(?:or)?|fatal|crit(?:ical)?|panic)\b")


def _log_codes(line):
    """Project one record into a fixed vocabulary. Do not copy text or identifiers."""
    if line.startswith("{"):
        entry = _object(_json(line))
        severity = entry.get("level") or entry.get("severity") or entry.get("levelname")
        status = entry.get("status_code") or entry.get("http_status") or entry.get("status")
    else:
        # In access logs the path and query are data. Only the response field
        # following the quoted HTTP request supplies the status code.
        head = line[:8192]
        code = _ACCESS_STATUS.search(head) if '"' in head else None
        prefix = head[:160].partition('"')[0] if code else head[:160]
        # A free-text HTTP status needs a delimiter. Ordinary log lines
        # without one can skip the second search over the whole prefix.
        if not code and ("=" in head or ":" in head):
            code = _STATUS_FIELD.search(head)
        match = _LEVEL_WORD.search(prefix)
        severity = match.group(1) if match else None
        status = code.group(1) if code else None
    level = _LOG_LEVELS.get(severity.lower(), "unknown") if isinstance(severity, str) else "unknown"
    if type(status) is int:
        status = str(status)
    code = status[0] + "xx" if isinstance(status, str) and re.fullmatch("[1-5][0-9]{2}", status) else None
    return level, code


def _logs(p, ctx):
    path = ctx.file(p["src"])
    limit = 64 * _MIB
    _size(path, limit)
    lines = blank = malformed = attention = consumed = 0
    levels = dict.fromkeys((*_LOG_LEVELS.values(), "unknown"), 0)
    http = dict.fromkeys(("1xx", "2xx", "3xx", "4xx", "5xx"), 0)
    pointers = []
    with path.open("rb") as stream:
        while raw := stream.readline(_MIB + 1):
            lines += 1
            consumed += len(raw)
            if len(raw) > _MIB or consumed > limit or lines > 1_000_000:
                raise ValueError("Log exceeds the line, byte or record limit")
            try:
                line = raw.decode("utf-8-sig" if lines == 1 else "utf-8").strip()
            except UnicodeError:
                raise ValueError("Expected a UTF-8 log") from None
            if "\x00" in line:
                raise ValueError("Expected plain text without NUL bytes")
            if not line:
                blank += 1
                continue
            try:
                level, status = _log_codes(line)
            except ValueError:
                malformed += 1
                continue
            levels[level] += 1
            if status:
                http[status] += 1
            if level in ("error", "critical") or status in ("4xx", "5xx"):
                attention += 1
                if len(pointers) < _MAX_POINTERS:
                    pointers.append(lines)
    summary = {"lines": lines, "blank": blank, "malformed": malformed, "levels": levels, "http": http,
               "attention": attention}
    return _report(ctx, "log-summary.json", summary, attention_lines=pointers)


_OPERATIONS = {
    "defense.sbom": _sbom,
    "defense.sbom_diff": _diff,
    "defense.licenses": _licenses,
    "defense.checksum": _checksum,
    "defense.binary_info": _binary_info,
    "defense.sarif": _sarif,
    "defense.policy": _policy,
    "defense.logs": _logs,
}


def run(op: str, p: dict, ctx) -> dict:
    if op not in _OPERATIONS:
        raise ValueError("Unknown defense operation")
    return _OPERATIONS[op](p, ctx)
