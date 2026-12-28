"""Fixed worker. Parse bounded sources supplied over stdin, never import them."""
from __future__ import annotations

import ast
import json
import sys


def _parse(source):
    tree = ast.parse(source, filename="<source>")
    for count, _ in enumerate(ast.walk(tree), 1):
        if count > 100_000:
            raise ValueError("单文件 AST 节点超过 100000")
    return tree


def _cycles(modules, edges):
    """Tarjan strongly connected components of explicit local imports."""
    links = {name: [] for name in modules}
    for caller, dependency in sorted(edges):
        links[caller].append(dependency)
    indices, low = {}, {}
    stack, active, result = [], set(), []

    def visit(name):
        indices[name] = low[name] = len(indices)
        stack.append(name)
        active.add(name)
        for target in links[name]:
            if target not in indices:
                visit(target)
                low[name] = min(low[name], low[target])
            elif target in active:
                low[name] = min(low[name], indices[target])
        if indices[name] == low[name]:
            group = []
            while True:
                top = stack.pop()
                active.remove(top)
                group.append(top)
                if top == name:
                    break
            if len(group) > 1 or (name, name) in edges:
                result.append(sorted(group))

    for name in sorted(modules):
        if name not in indices:
            visit(name)
    return sorted(result)


def _imports(files):
    paths = {row["module"]: row["file"] for row in files}
    local_roots = {module.split(".")[0] for module in paths}
    edges, stdlib, external = set(), set(), set()
    errors, unresolved = [], []
    count = 0
    for row in files:
        try:
            tree = _parse(row["source"])
        except SyntaxError as exc:
            errors.append({"file": row["file"], "line": exc.lineno or 1})
            continue
        current = row["module"]
        package = current.split(".")
        if not row["package"]:
            package.pop()
        for stmt in ast.walk(tree):
            if not isinstance(stmt, (ast.Import, ast.ImportFrom)):
                continue
            from_import = isinstance(stmt, ast.ImportFrom)
            level = stmt.level if from_import else 0
            for alias in stmt.names:
                count += 1
                if count > 8192 or len(alias.name) > 256:
                    raise ValueError("导入项超过 8192 或导入名称过长")
                base = (stmt.module or "") if from_import else alias.name
                if len(base) > 256:
                    raise ValueError("导入模块名称过长")
                if level:
                    if level > len(package):
                        unresolved.append({"module": current, "line": stmt.lineno, "target": "." * min(level, 16) + base})
                        continue
                    prefix = package[:len(package) - level + 1]
                    base = ".".join([*prefix, base] if base else prefix)
                child = base + "." + alias.name
                if from_import and child in paths:
                    edges.add((current, child))
                elif base in paths:
                    edges.add((current, base))
                else:
                    root = base.split(".")[0]
                    if level or root in local_roots:
                        unresolved.append({"module": current, "line": stmt.lineno, "target": base})
                    elif root in sys.stdlib_module_names:
                        stdlib.add(root)
                    else:
                        external.add(root)
    return {
        "paths": paths,
        "edges": sorted(edges),
        "cycles": _cycles(paths, edges),
        "stdlib": sorted(stdlib),
        "external": sorted(external),
        "unresolved": unresolved,
        "errors": errors,
    }


def _api(source):
    """Compare AST shapes in memory. Keep values and expressions out of reports."""
    symbols = {}
    counter = 0

    def shape(node):
        if isinstance(node, list):
            return [shape(item) for item in node]
        return ast.dump(node, include_attributes=False) if node is not None else None

    def collect(body, prefix=""):
        nonlocal counter
        for node in body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if node.name.startswith("_") and node.name != "__init__":
                continue
            counter += 1
            name = prefix + node.name
            if counter > 4096 or len(name) > 256:
                raise ValueError("接口定义超过 4096 或名称过长")
            signature = {
                "kind": type(node).__name__,
                "decorators": shape(node.decorator_list),
                "type_parameters": shape(getattr(node, "type_params", [])),
            }
            if isinstance(node, ast.ClassDef):
                signature.update(bases=shape(node.bases), keywords=shape(node.keywords))
                collect(node.body, name + ".")
            else:
                signature.update(parameters=shape(node.args), returns=shape(node.returns))
            symbols.setdefault(name, []).append((node.lineno, signature))

    collect(_parse(source).body)
    return symbols


def _diff(baseline, candidate):
    old, new = _api(baseline), _api(candidate)
    added = sorted(new.keys() - old.keys())
    removed = sorted(old.keys() - new.keys())
    changes = {}
    for key in sorted(old.keys() & new.keys()):
        before = [signature for _, signature in old[key]]
        after = [signature for _, signature in new[key]]
        if before == after:
            continue
        fields = set()
        if len(before) != len(after):
            fields.add("declaration_count")
        for first, second in zip(before, after, strict=False):
            fields.update(k for k in first.keys() | second.keys() if first.get(k) != second.get(k))
        changes[key] = {"fields": sorted(fields),
                        "old_lines": [n for n, _ in old[key]], "new_lines": [n for n, _ in new[key]]}
    return {"added": added, "removed": removed, "changed": sorted(changes), "details": changes}


def main():
    request = json.load(sys.stdin.buffer)
    try:
        if request["mode"] == "imports":
            result = _imports(request["files"])
        else:
            result = _diff(request["baseline"], request["candidate"])
    except SyntaxError as exc:
        result = {"error": f"Python 语法有误，请检查输入文件第 {exc.lineno or 1} 行。"}
    except (RecursionError, ValueError, OverflowError, MemoryError):
        result = {"error": "Python 源码过于复杂，或超出节点、导入项、定义数或名称长度限制。"}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf8"))


if __name__ == "__main__":
    main()
