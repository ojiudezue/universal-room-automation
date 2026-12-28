"""SIGKILL-safe mutation-drill sandbox.

Shared helper for tests that used to write production source in place
inside a `try/finally`. If a hard SIGKILL (concurrency-guard kill, OOM,
^C bypass) or a concurrent `git stash`/`git pull` interrupts such a
drill, production code is left mutated on disk (observed live on
2026-09-26: ``return 0.0  # B2c-1 stubbed`` left in energy.py by
test_evse_drain_precedence_session_b2c1_fixup.py).

Pattern (mirrored from
quality/tests/test_owner_registry_mutation_matrix.py, v5.100.9): copy
the two mutable trees (`custom_components/`, `quality/`) to a tmp dir,
symlink everything else at the repo root, mutate exactly one file in
the tmp copy, then run the anchor test in a subprocess with
``cwd=tmp_root`` and ``PYTHONPATH`` prefixed by ``tmp_root`` so imports
and ``Path(__file__).resolve()``-based source reads all resolve
against the mutated tree. The real production file is NEVER opened for
write; an md5 invariant across every drill proves it.

`quality/` is copied (not symlinked) so anchor tests that resolve
``Path(__file__).resolve().parents[2]`` don't follow a symlink back to
the real repo and read the unmutated production source.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# _REPO = the worktree root (three parents up from this file:
# quality/tests/_mutation_sandbox.py -> quality/tests -> quality -> repo).
_REPO = Path(__file__).resolve().parent.parent.parent
_CC = _REPO / "custom_components"


def _md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def _clear_pycache_at(root: Path) -> None:
    for r, dirs, _ in os.walk(root):
        if "__pycache__" in dirs:
            shutil.rmtree(Path(r) / "__pycache__", ignore_errors=True)


def apply_mutation_in_sandbox(
    prod_path: Path,
    swap_from: str = None,
    swap_to: str = None,
    anchor_test_file: Path = None,
    anchor_test_name: str = None,
    expect: str = "KILLED",
    extra_pytest_args: tuple = (),
    mutator=None,
    timeout: float = 180.0,
) -> subprocess.CompletedProcess:
    """Mutate ``prod_path`` in a tmp copy of the repo, then run
    ``anchor_test_file::anchor_test_name`` in a subprocess against the
    mutated tree.

    Args:
        prod_path: absolute path to the production file under
            ``custom_components/`` to mutate.
        swap_from / swap_to: single-shot string replacement performed
            against the tmp copy of ``prod_path``. Must be unique in
            the source; asserts if missing or a no-op.
        anchor_test_file: absolute path (under ``quality/``) of the
            test file containing the anchor test.
        anchor_test_name: pytest node name of the anchor to run
            (bare function or ``Class::method``).
        expect: ``"KILLED"`` (mutation flips the anchor RED) or
            ``"SURVIVES"`` (anchor stays GREEN under mutation).

    Invariants:
        * Real production source is NEVER opened for write. Asserts
          ``md5(prod_path)`` is unchanged after the drill.
        * ``PYTHONDONTWRITEBYTECODE=1`` and ``-p no:cacheprovider`` in
          the subprocess so stale ``.pyc`` cannot mask the mutation.
    """
    assert prod_path.is_absolute(), f"prod_path must be absolute: {prod_path}"
    assert anchor_test_file.is_absolute(), (
        f"anchor_test_file must be absolute: {anchor_test_file}"
    )

    original = prod_path.read_text(encoding="utf-8")
    if mutator is not None:
        mutated = mutator(original)
    else:
        assert swap_from is not None and swap_to is not None, (
            "either mutator=callable OR (swap_from, swap_to) is required"
        )
        assert swap_from in original, (
            f"swap_from anchor missing in {prod_path.name}: "
            f"{swap_from[:120]!r}"
        )
        mutated = original.replace(swap_from, swap_to, 1)
    assert mutated != original, "mutation was a no-op"
    md5_before = _md5(prod_path)

    with tempfile.TemporaryDirectory(prefix="ura_mut_") as td:
        tmp_root = Path(td)
        # Symlink every top-level entry EXCEPT custom_components and
        # quality (both must be real dirs so mutation writes / .resolve()
        # of test __file__ land on the mutated tree, not the real repo).
        for entry in _REPO.iterdir():
            if entry.name in ("custom_components", "quality"):
                continue
            (tmp_root / entry.name).symlink_to(entry)
        shutil.copytree(
            _CC, tmp_root / "custom_components", symlinks=False,
        )
        shutil.copytree(
            _REPO / "quality", tmp_root / "quality", symlinks=False,
        )

        # TEST-HARNESS D7: the target may also be a TEST file under quality/
        # (donor-fix drills mutate the donor test, not production). Both
        # trees are real copies, so resolve relative to the repo root.
        rel_prod = prod_path.resolve().relative_to(_REPO)
        if rel_prod.parts[0] not in ("custom_components", "quality"):
            raise ValueError(
                f"mutation target must live under custom_components/ or quality/: {prod_path}"
            )
        tmp_target = tmp_root / rel_prod
        # Mutation is applied AFTER the baseline run (see below).

        rel_test = anchor_test_file.resolve().relative_to(_REPO)
        tmp_test = tmp_root / rel_test

        _clear_pycache_at(tmp_root)

        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join([
            str(tmp_root),
            str(tmp_root / "quality"),
        ])
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        def _run_anchor():
            return subprocess.run(
                [
                    sys.executable, "-B", "-m", "pytest",
                    f"{tmp_test}::{anchor_test_name}",
                    "-x", "-p", "no:cacheprovider", "--tb=short", "-q",
                    *extra_pytest_args,
                ],
                env=env, cwd=str(tmp_root),
                capture_output=True, text=True,
                timeout=timeout,
            )

        # M1 (2026-09-28): baseline-green run BEFORE mutation. If the
        # anchor is not green unmutated in the sandbox, ALL downstream
        # rc!=0 signals are ambiguous (collection error, no-tests-ran,
        # xfail-strict, unrelated failure). Fail loudly here so the
        # drill cannot vacuously "kill" a broken anchor.
        baseline = _run_anchor()
        if baseline.returncode != 0:
            raise AssertionError(
                "anchor is not green unmutated (baseline rc="
                f"{baseline.returncode}); every kill would be vacuous. "
                f"Fix the anchor first.\n"
                f"BASELINE STDOUT:\n{baseline.stdout[-2000:]}\n"
                f"BASELINE STDERR:\n{baseline.stderr[-1000:]}"
            )

        # Now apply the mutation to the tmp copy and re-run.
        tmp_target.write_text(mutated, encoding="utf-8")
        _clear_pycache_at(tmp_root)
        result = _run_anchor()

    # SIGKILL-safe invariant: the real production file was NEVER touched.
    md5_after = _md5(prod_path)
    assert md5_after == md5_before, (
        f"SIGKILL-safe invariant violated: {prod_path} was modified by the "
        f"drill (md5 {md5_before} -> {md5_after})."
    )

    # M1: log rc for every drill so the run trail is auditable.
    print(
        f"[mutation_sandbox] anchor={anchor_test_file.name}::"
        f"{anchor_test_name} baseline_rc={baseline.returncode} "
        f"mutated_rc={result.returncode} expect={expect}"
    )

    if expect == "KILLED":
        # M1: require rc==1 AND " failed" in output. rc=2 (collection
        # error), rc=4 (no tests ran), rc=5 (no tests collected) etc.
        # are NOT real kills.
        assert result.returncode == 1 and " failed" in (
            result.stdout + result.stderr
        ), (
            f"expected KILLED (rc==1 + ' failed' in output); got "
            f"returncode={result.returncode}\n"
            f"STDOUT:\n{result.stdout[-2000:]}\n"
            f"STDERR:\n{result.stderr[-1000:]}"
        )
    elif expect == "RED":
        # TEST-HARNESS D1: like KILLED, but a teardown ERROR also counts
        # (e.g. the phcc leak detector catching a thread the mutant leaked).
        # Still rc==1 only — collection errors (rc=2) etc. are not kills.
        _out = result.stdout + result.stderr
        assert result.returncode == 1 and (
            " failed" in _out or " error" in _out
        ), (
            f"expected RED (rc==1 + ' failed'/' error' in output); got "
            f"returncode={result.returncode}\n"
            f"STDOUT:\n{result.stdout[-2000:]}\n"
            f"STDERR:\n{result.stderr[-1000:]}"
        )
    elif expect == "SURVIVES":
        assert result.returncode == 0, (
            f"expected SURVIVES (anchor GREEN under mutation); got returncode="
            f"{result.returncode}\nSTDOUT:\n{result.stdout[-2000:]}\n"
            f"STDERR:\n{result.stderr[-1000:]}"
        )
    else:
        raise ValueError(f"expect must be KILLED, RED or SURVIVES, got {expect!r}")

    return result


# ---------------------------------------------------------------------------
# TEST-HARNESS D1 (2026-10-17): in-process mutation WITHOUT touching disk.
# ---------------------------------------------------------------------------
# Several drills used to write a mutant to the real production file and then
# ``importlib.reload`` the module, restoring in ``finally``. Any exception
# between the write and the ``try`` (or a hard kill) leaked the mutant into
# the tree. This helper compiles the mutated source and executes it into the
# EXISTING module's namespace — exactly what ``importlib.reload`` does, minus
# the disk round-trip — then puts the module's original objects back. The production file is only ever READ; an md5 invariant proves it.
import contextlib as _contextlib  # noqa: E402


@_contextlib.contextmanager
def mutated_module_in_memory(module, mutator=None, *, swap_from=None, swap_to=None):
    """Yield ``(module, mutated_text)`` with ``module`` running mutated code.

    ``mutator(original_text) -> mutated_text`` OR a single-shot
    ``swap_from`` -> ``swap_to`` replacement (must be present, must change).
    On exit the module gets its ORIGINAL objects back (same classes, enums and
    sentinels), and the file's md5 is asserted unchanged. Re-executing the
    source instead would build new ones, and files that imported the old ones
    then fail identity checks later in the run (SUITE-ORDER-POLLUTION-1).
    """
    path = Path(module.__file__)
    original = path.read_text(encoding="utf-8")
    if mutator is not None:
        mutated = mutator(original)
    else:
        assert swap_from is not None and swap_to is not None, (
            "either mutator=callable OR (swap_from, swap_to) is required"
        )
        assert swap_from in original, (
            f"swap_from anchor missing in {path.name}: {swap_from[:120]!r}"
        )
        mutated = original.replace(swap_from, swap_to, 1)
    assert mutated != original, "mutation was a no-op"
    md5_before = _md5(path)
    saved = dict(module.__dict__)
    try:
        exec(compile(mutated, str(path), "exec"), module.__dict__)
        yield module, mutated
    finally:
        for name in [n for n in module.__dict__ if n not in saved]:
            del module.__dict__[name]
        module.__dict__.update(saved)
        assert _md5(path) == md5_before, (
            f"in-memory mutation invariant violated: {path} changed on disk"
        )
