"""Content-keyed in-process compile cache (TEST-STRATEGY-REARCH-1 runtime slice).

WHY. The suite runs with PYTHONDONTWRITEBYTECODE=1 and __pycache__ purged (stale .pyc
gave false mutation PASSes, see feedback_mutation_verification_pycache_staleness), and
many files re-import production modules per test (``_d7_isolation.import_scope`` purges
and re-imports). Every re-import recompiled from source: in
test_optimization_coordinator.py, ``compile()`` was 33 s of the file's 43 s.

WHAT. ``SourceLoader.source_to_code`` is memoised on (path, sha256 of the source bytes,
optimize). The key is the CONTENT, so a source mutation (drill, tree-integrity restore)
always misses and compiles the new text: there is no staleness window, unlike .pyc
mtime validation. Code objects are immutable; each import still execs into a fresh
module namespace. Nothing is written to disk.

Kill switch: URA_NO_COMPILE_CACHE=1 runs with the stock loader.
"""
from __future__ import annotations

import hashlib
import importlib._bootstrap_external as _bx
import os

_ORIG = _bx.SourceLoader.source_to_code
_CACHE: dict[tuple, object] = {}
STATS = {"hits": 0, "misses": 0}


def _key(data, path, optimize):
    if isinstance(data, str):
        raw = data.encode("utf-8", "surrogatepass")
    elif isinstance(data, (bytes, bytearray, memoryview)):
        raw = bytes(data)
    else:  # an AST or other compile() input: not cacheable by content
        return None
    return (str(path), hashlib.sha256(raw).digest(), optimize)


def _cached_source_to_code(self, data, path, *, _optimize=-1):
    k = _key(data, path, _optimize)
    if k is None:
        return _ORIG(self, data, path, _optimize=_optimize)
    code = _CACHE.get(k)
    if code is None:
        STATS["misses"] += 1
        code = _ORIG(self, data, path, _optimize=_optimize)
        _CACHE[k] = code
    else:
        STATS["hits"] += 1
    return code


def install() -> bool:
    if os.environ.get("URA_NO_COMPILE_CACHE", "").strip() in ("1", "true", "yes"):
        return False
    _bx.SourceLoader.source_to_code = _cached_source_to_code
    return True


def uninstall() -> None:
    _bx.SourceLoader.source_to_code = _ORIG
    _CACHE.clear()


_INSTALLED = install()


def pytest_unconfigure(config):
    if _INSTALLED:
        uninstall()
