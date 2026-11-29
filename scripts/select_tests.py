#!/usr/bin/env python3
"""Pick the test files a change can affect (TEST-STRATEGY-REARCH-1 runtime, item 3).

For PRE-REVIEW loops only. The serial full name-diff (scripts/suite_namediff.py) stays the
deploy gate: this selector is a heuristic and can miss a test that reaches a module through a
path it cannot see (a string built at runtime, a subprocess on a copied tree).

How it selects:
  1. Changed files = `git diff --name-only <base>...HEAD` plus uncommitted/untracked changes.
  2. Production import graph of custom_components/universal_room_automation is built with
     `ast` (absolute and relative imports). Affected modules = the changed modules plus every
     module that imports them transitively, only with --transitive (default: the changed
     modules; hubs such as coordinator.py make the transitive set nearly the whole suite).
  3. A test file is selected when it is itself changed, or it references an affected module:
     an import of it, its dotted name in a string (importlib / patch targets), or its
     package-relative path ("domain_coordinators/hvac.py").
  4. References propagate through the test tree's own imports (a test importing another
     test's rig, or a helper that reaches the module, is selected). A changed helper selects
     its importers. A changed conftest*.py, pytest.ini or scripts/suite_namediff.py selects
     everything (prints ALL).

Usage:
  python3 scripts/select_tests.py [--base develop] [--transitive] [--files a.py b.py] [--explain]
Prints one test path per line (or ALL); --explain prints why each was picked on stderr.
Feed it to the wrapper: suite_namediff.py --branch-dir . --files $(scripts/select_tests.py)
"""
from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PKG = "custom_components.universal_room_automation"
PKG_DIR = REPO / "custom_components" / "universal_room_automation"
TESTS = REPO / "quality" / "tests"
SELECT_ALL = ("quality/tests/conftest.py", "quality/tests/conftest_db.py", "pytest.ini",
              "scripts/suite_namediff.py")


def _git(*args: str) -> list[str]:
    r = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True)
    return [l.strip() for l in r.stdout.splitlines() if l.strip()] if r.returncode == 0 else []


def changed_files(base: str) -> list[str]:
    out = set(_git("diff", "--name-only", f"{base}...HEAD"))
    out |= set(_git("diff", "--name-only", "HEAD"))
    out |= set(_git("ls-files", "--others", "--exclude-standard"))
    return sorted(out)


def module_name(path: Path) -> str:
    rel = path.relative_to(REPO).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _imports(tree: ast.AST, this_mod: str, is_pkg: bool) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = this_mod.split(".")
                if not is_pkg:
                    base = base[:-1]
                base = base[: len(base) - (node.level - 1)] if node.level > 1 else base
                prefix = ".".join(base + ([node.module] if node.module else []))
            else:
                prefix = node.module or ""
            out.add(prefix)
            out.update(f"{prefix}.{a.name}" for a in node.names)
    return out


def prod_graph() -> dict[str, set[str]]:
    """module -> set of first-party modules it imports."""
    mods = {module_name(p): p for p in PKG_DIR.rglob("*.py")}
    graph: dict[str, set[str]] = {}
    for m, p in mods.items():
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            graph[m] = set()
            continue
        graph[m] = {i for i in _imports(tree, m, p.name == "__init__.py") if i in mods}
    return graph


def affected(changed_mods: set[str], graph: dict[str, set[str]], direct: bool) -> set[str]:
    out = set(changed_mods)
    if direct:
        return out
    rev: dict[str, set[str]] = {}
    for m, deps in graph.items():
        for d in deps:
            rev.setdefault(d, set()).add(m)
    stack = list(changed_mods)
    while stack:
        for importer in rev.get(stack.pop(), ()):
            if importer not in out:
                out.add(importer)
                stack.append(importer)
    return out


def _needles(mod: str) -> list[str]:
    """Strings that mean a test reaches `mod`."""
    rel = mod[len(PKG) + 1:] if mod.startswith(PKG + ".") else ""
    out = [mod]
    if rel:
        out.append(rel.replace(".", "/") + ".py")
        # `from custom_components.universal_room_automation.domain_coordinators import hvac`
        head, _, tail = mod.rpartition(".")
        out.append(f"from {head} import {tail}")
        # f"{_PKG}.crossing_vision" and import_module(".hvac", package=...) forms.
        out.append("}." + rel)
        out.append('"' + rel + '"')
        out.append("'" + rel + "'")
    return out


def select(changed: list[str], direct: bool, explain: bool) -> list[str] | None:
    if any(c in SELECT_ALL or Path(c).name.startswith("conftest") for c in changed):
        return None
    why: dict[str, str] = {}
    changed_mods: set[str] = set()
    helper_mods: set[str] = set()
    for c in changed:
        p = REPO / c
        if c.startswith("custom_components/universal_room_automation/") and c.endswith(".py"):
            changed_mods.add(module_name(p))
        elif c.startswith("quality/tests/") and c.endswith(".py"):
            if Path(c).name.startswith("test_"):
                if p.exists():
                    why[c] = "changed test file"
            else:
                helper_mods.add(Path(c).stem)
    graph = prod_graph()
    mods = affected(changed_mods, graph, direct)
    # The package root __init__ imports most modules, so it is "affected" by nearly any
    # change, and nearly every test names it. Keep it only when it changed itself.
    if PKG not in changed_mods:
        mods.discard(PKG)
    pkgs = {m for m in mods if (REPO / Path(*m.split(".")) / "__init__.py").exists()}
    needles = {}
    for m in sorted(mods):
        for n in _needles(m):
            # Word boundary so ".sensor" does not match ".sensor_registry"; a package name
            # must not be followed by "." either (its submodules are needles of their own).
            tail = r"(?![\w.])" if m in pkgs and n == m else r"(?!\w)"
            needles[n] = (re.compile(re.escape(n) + tail), m)
    # Every .py under quality/tests: direct hits, then propagate through the test tree's own
    # imports (test_a imports test_b's rig; a helper module imports production code).
    files = {p.stem: p for p in TESTS.rglob("*.py")}
    texts = {stem: p.read_text(encoding="utf-8", errors="replace") for stem, p in files.items()}
    imp_re = re.compile(r"^\s*(?:from|import)\s+([A-Za-z_]\w*)", re.M)
    reached: dict[str, str] = {}
    for stem, text in texts.items():
        hit = next((m for n, (rx, m) in needles.items() if n in text and rx.search(text)), None)
        if hit:
            reached[stem] = f"references {hit}"
    for h in helper_mods:
        if h in files:
            reached.setdefault(h, "changed helper")
    test_imports = {stem: {i for i in imp_re.findall(t) if i in files and i != stem}
                    for stem, t in texts.items()}
    grew = True
    while grew:
        grew = False
        for stem, deps in test_imports.items():
            if stem in reached:
                continue
            via = next((d for d in sorted(deps) if d in reached), None)
            if via:
                reached[stem] = f"imports {via}"
                grew = True
    for stem, reason in reached.items():
        p = files[stem]
        if p.name.startswith("test_"):
            why.setdefault(str(p.relative_to(REPO)), reason)
    if explain:
        print(f"[select_tests] changed prod modules={len(changed_mods)} affected={len(mods)} "
              f"helpers={sorted(helper_mods)} selected={len(why)}", file=sys.stderr)
        for k, v in sorted(why.items()):
            print(f"  {k}: {v}", file=sys.stderr)
    return sorted(why)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="develop")
    ap.add_argument("--transitive", action="store_true",
                    help="also select tests of modules that import the changed ones (measured "
                         "2026-11-29: hub modules make this ~620 of 827 files for most changes)")
    ap.add_argument("--files", nargs="*", help="treat these as the changed files (skip git)")
    ap.add_argument("--explain", action="store_true")
    a = ap.parse_args(argv)
    changed = a.files if a.files is not None else changed_files(a.base)
    sel = select(changed, not a.transitive, a.explain)
    if sel is None:
        print("ALL")
    else:
        print("\n".join(sel))
    return 0


if __name__ == "__main__":
    sys.exit(main())
