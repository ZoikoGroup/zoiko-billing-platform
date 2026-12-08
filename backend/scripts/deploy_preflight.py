#!/usr/bin/env python3
"""Deploy pre-flight, run on the GitHub runner BEFORE anything on the server changes.

Why: on 4 Dec 2026 the deploy replaced the code on the server (`git reset --hard`) and only then found that a tax key was
missing. The job stopped, but the new code was already on disk and a later restart loaded it against an un-migrated
database. Every check here therefore runs on the runner, before the SSH step; if one fails the server is never contacted
and production stays 100% on the old version.

Checks (all fail closed):
  secrets   required secrets are present and non-empty (prints SET / MISSING, never a value); the encryption key is a
            valid Fernet key (urlsafe base64 of 32 bytes) and is not the hash key. The format check reads the value
            in memory only.
  heads     the NEW code (checked out on the runner) has exactly one Alembic head, read from the migration files.
  ci        the commit being deployed has a green CI run. CI does not run on pushes to main, so a merge commit is
            judged by its own check runs, or, when it has none, by those of its second parent (the pull request head).
            Unknown means refuse.

Standard library only (the runner has no project dependencies at this point).

    python backend/scripts/deploy_preflight.py all --repo OWNER/REPO --sha SHA
    python backend/scripts/deploy_preflight.py secrets --names A,B --optional C --encryption-key A --hash-key B
    python backend/scripts/deploy_preflight.py heads --versions backend/alembic/versions

Exit code 0 = go, 1 = refuse (reasons printed as ::error:: lines), 2 = bad usage.
"""
from __future__ import annotations

import argparse
import ast
import base64
import binascii
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

# Production secrets the deploy refuses to run without. TAX_* are installed on the server by the workflow.
# BILLING_SECRET_KEY is required by startup_guards.py in production; see REQUIRED_NOTE below.
DEFAULT_REQUIRED = ("TAX_IDENTIFIER_ENCRYPTION_KEY", "TAX_IDENTIFIER_HASH_KEY")
DEFAULT_OPTIONAL = ("BILLING_SECRET_KEY",)
# The CI jobs that must be green (names as defined in .github/workflows/ci.yml).
REQUIRED_CHECKS = ("backend-tests", "frontend-tests")

GITHUB_API = "https://api.github.com"
REQUIRED_NOTE = (
    "BILLING_SECRET_KEY is required by the production boot guard but is still kept in the VM environment, not in "
    "GitHub secrets, so a missing GitHub secret is only a warning until it is moved (RELEASE_RUNBOOK.md)."
)


class Refusal(Exception):
    """A pre-flight check failed; the message is printed and the deploy stops."""


class Pending(Refusal):
    """CI is not decided yet: `running` (a required check has not finished) or `absent` (no runs registered yet).
    check_ci waits for it when given time to; once the time is up it is an ordinary refusal."""

    def __init__(self, message: str, kind: str):
        super().__init__(message)
        self.kind = kind


# ── secrets ────────────────────────────────────────────────────────────────────────────────────────────────────────
def check_secrets(
    env: Dict[str, str],
    required: Sequence[str] = DEFAULT_REQUIRED,
    optional: Sequence[str] = DEFAULT_OPTIONAL,
    encryption_key: Optional[str] = "TAX_IDENTIFIER_ENCRYPTION_KEY",
    hash_key: Optional[str] = "TAX_IDENTIFIER_HASH_KEY",
) -> Tuple[List[str], List[str]]:
    """Returns (report lines, problems). Report lines carry names and SET/MISSING only, never a value."""
    lines: List[str] = []
    problems: List[str] = []
    for name in required:
        present = bool((env.get(name) or "").strip())
        lines.append(f"{name}: {'SET' if present else 'MISSING'} (required)")
        if not present:
            problems.append(f"required secret {name} is missing or empty in GitHub Actions secrets")
    for name in optional:
        present = bool((env.get(name) or "").strip())
        lines.append(f"{name}: {'SET' if present else 'MISSING'} (optional)")
    if encryption_key and (env.get(encryption_key) or "").strip():
        if not _is_fernet_key(env[encryption_key].strip()):
            problems.append(f"{encryption_key} is not a valid Fernet key (it must be urlsafe base64 of exactly 32 bytes)")
    if encryption_key and hash_key:
        enc, hsh = (env.get(encryption_key) or "").strip(), (env.get(hash_key) or "").strip()
        if enc and hsh and enc == hsh:
            problems.append(f"{encryption_key} and {hash_key} must be two different values")
    return lines, problems


def _is_fernet_key(value: str) -> bool:
    try:
        return len(base64.urlsafe_b64decode(value.encode("ascii"))) == 32
    except (binascii.Error, ValueError, UnicodeEncodeError):
        return False


# ── alembic heads, straight from the files ─────────────────────────────────────────────────────────────────────────
def _literal(node: ast.AST):
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError):
        return None


def read_revisions(versions_dir: Path) -> Dict[str, Tuple[str, ...]]:
    """{revision: (down_revision, ...)} read with `ast` (no import, no database)."""
    revisions: Dict[str, Tuple[str, ...]] = {}
    for path in sorted(Path(versions_dir).glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        found: Dict[str, object] = {}
        for node in tree.body:
            targets: List[ast.AST] = []
            if isinstance(node, ast.Assign):
                targets, value = list(node.targets), node.value
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                targets, value = [node.target], node.value
            else:
                continue
            for target in targets:
                if isinstance(target, ast.Name) and target.id in ("revision", "down_revision"):
                    found[target.id] = _literal(value)
        rev = found.get("revision")
        if not isinstance(rev, str):
            raise Refusal(f"{path.name}: no literal `revision = '...'`")
        if rev in revisions:
            raise Refusal(f"duplicate revision id {rev} (in {path.name})")
        down = found.get("down_revision")
        if down is None:
            parents: Tuple[str, ...] = ()
        elif isinstance(down, str):
            parents = (down,)
        elif isinstance(down, (tuple, list)):
            parents = tuple(down)
        else:
            raise Refusal(f"{path.name}: down_revision is not a literal")
        revisions[rev] = parents
    return revisions


def find_heads(revisions: Dict[str, Tuple[str, ...]]) -> List[str]:
    referenced = {parent for parents in revisions.values() for parent in parents}
    return sorted(set(revisions) - referenced)


def check_single_head(versions_dir: Path) -> str:
    revisions = read_revisions(versions_dir)
    if not revisions:
        raise Refusal(f"no migrations found in {versions_dir}")
    missing = sorted({p for parents in revisions.values() for p in parents if p not in revisions})
    if missing:
        raise Refusal(f"migrations point at parents that do not exist: {', '.join(missing)}")
    heads = find_heads(revisions)
    if len(heads) != 1:
        raise Refusal(
            f"alembic has {len(heads)} heads ({', '.join(heads)}); `alembic upgrade head` would fail on the server. "
            "Re-parent the newer migration onto the latest head before merging."
        )
    return heads[0]


# ── CI status of the commit ────────────────────────────────────────────────────────────────────────────────────────
Fetch = Callable[[str, str], dict]


def github_fetch(url: str, token: str) -> dict:
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "deploy-preflight",
    })
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 (fixed https host)
        return json.loads(response.read().decode("utf-8"))


def _check_runs(fetch: Fetch, repo: str, sha: str, token: str) -> List[dict]:
    data = fetch(f"{GITHUB_API}/repos/{repo}/commits/{sha}/check-runs?per_page=100", token)
    return list(data.get("check_runs") or [])


def _judge(runs: Iterable[dict], required: Sequence[str]) -> Tuple[Optional[bool], str]:
    """(True, '') all required checks succeeded; (False, reason) one failed or is unfinished; (None, reason) none seen."""
    by_name: Dict[str, List[dict]] = {}
    for run in runs:
        by_name.setdefault(run.get("name", ""), []).append(run)
    missing = [name for name in required if name not in by_name]
    if len(missing) == len(required):
        return None, "no CI check runs on this commit"
    if missing:
        return False, f"required check(s) not found: {', '.join(missing)}"
    # CI runs the same commit more than once (on the branch push and on the pull request, and on a re-run). One green
    # run proves the commit, so a duplicate still running does not hold the deploy (8 Dec 2026: pre-flight waited
    # 48 min on a second copy after the first had passed). Between a failed and a green run the later one decides,
    # as GitHub itself treats re-runs: a red run superseded by a newer green one (or a newer one still running) is
    # not a verdict on the code. A tie counts as red. Cancelled/skipped runs are ignored.
    for name in required:
        runs_for_name = by_name[name]
        done = [r for r in runs_for_name if r.get("status") == "completed"]
        green = [_started(r) for r in done if r.get("conclusion") == "success"]
        red = [r for r in done if r.get("conclusion") not in ("success",) + _IGNORED_CONCLUSIONS]
        running = [_started(r) for r in runs_for_name if r.get("status") != "completed"]
        last_red = max((_started(r) for r in red), default=None)
        if green and (last_red is None or max(green) > last_red):
            continue
        if red and not (running and max(running) > last_red):
            latest = max(red, key=_started)
            return False, f"check {name} concluded {latest.get('conclusion')}"
        if running:
            return False, f"check {name} has not finished (in_progress)"
        return False, f"check {name} concluded {runs_for_name[0].get('conclusion')}"
    return True, ""


def _started(run: dict) -> str:
    """ISO-8601 start time (sorts as text); runs without one sort first."""
    return run.get("started_at") or ""


# A superseded or duplicate run, not a verdict on the code.
_IGNORED_CONCLUSIONS = ("cancelled", "skipped", "stale")


def _check_ci_once(repo: str, sha: str, token: str, fetch: Fetch, required: Sequence[str]) -> str:
    try:
        ok, reason = _judge(_check_runs(fetch, repo, sha, token), required)
        if ok:
            return f"CI green on {sha[:7]}"
        if ok is False:
            if "not finished" in reason or "not found" in reason:
                raise Pending(f"CI is not green on {sha[:7]}: {reason}", "running")
            raise Refusal(f"CI is not green on {sha[:7]}: {reason}")
        # No runs on the commit itself: a merge commit on main is judged by the pull request head (its second parent).
        commit = fetch(f"{GITHUB_API}/repos/{repo}/commits/{sha}", token)
        parents = [p.get("sha", "") for p in commit.get("parents") or []]
        if len(parents) < 2:
            raise Pending(f"CI status unknown for {sha[:7]}: {reason} and it is not a merge commit (refusing)", "absent")
        head = parents[1]
        ok, reason2 = _judge(_check_runs(fetch, repo, head, token), required)
        if ok:
            return f"CI green on pull request head {head[:7]} (parent of merge commit {sha[:7]})"
        message = f"CI is not proven green for {sha[:7]}: {reason}; pull request head {head[:7]}: {reason2}"
        if ok is False and ("not finished" in reason2 or "not found" in reason2):
            raise Pending(message, "running")
        raise Refusal(message)
    except Refusal:
        raise
    except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
        raise Refusal(f"cannot verify CI ({type(exc).__name__}); refusing: unknown is not green") from None


def check_ci(
    repo: str,
    sha: str,
    token: str,
    fetch: Fetch = github_fetch,
    required: Sequence[str] = REQUIRED_CHECKS,
    wait_seconds: float = 0,
    absent_grace_seconds: float = 180,
    poll_seconds: float = 30,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> str:
    """Returns a one-line description of the commit that proved CI green; raises Refusal otherwise.

    A push to main starts this deploy and CI at the same moment, so CI is usually still running (or not even
    registered) when pre-flight starts. With wait_seconds it polls until CI is decided: up to wait_seconds while a
    required check runs, and up to absent_grace_seconds for runs to appear at all (a commit CI never runs on
    should not hold the deploy for the full wait). A failed check is refused at once, never waited on."""
    if not (repo and sha and token):
        raise Refusal("cannot verify CI: repository, commit or token not provided (refusing: unknown is not green)")
    start = clock()
    while True:
        try:
            return _check_ci_once(repo, sha, token, fetch, required)
        except Pending as pending:
            limit = wait_seconds if pending.kind == "running" else min(wait_seconds, absent_grace_seconds)
            if clock() - start + poll_seconds > limit:
                raise Refusal(str(pending)) from None
            print(f"Waiting for CI: {pending}", flush=True)
            sleep(poll_seconds)


def _split(value: str) -> List[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def run(argv: Optional[Sequence[str]] = None, env: Optional[Dict[str, str]] = None, fetch: Fetch = github_fetch) -> int:
    env = dict(os.environ) if env is None else env
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("command", choices=["all", "secrets", "heads", "ci"])
    parser.add_argument("--names", default=",".join(DEFAULT_REQUIRED), help="required secret names, comma separated")
    parser.add_argument("--optional", default=",".join(DEFAULT_OPTIONAL))
    parser.add_argument("--encryption-key", default="TAX_IDENTIFIER_ENCRYPTION_KEY")
    parser.add_argument("--hash-key", default="TAX_IDENTIFIER_HASH_KEY")
    parser.add_argument("--versions", default="backend/alembic/versions")
    parser.add_argument("--repo", default=env.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--sha", default=env.get("GITHUB_SHA", ""))
    parser.add_argument("--ci-wait", type=float, default=0,
                        help="seconds to wait for CI that is still running on the commit (0: decide now)")
    parser.add_argument("--ci", choices=["require", "warn"], default="require",
                        help="`warn` is for staging, which deploys arbitrary refs for rehearsal")
    args = parser.parse_args(argv)

    problems: List[str] = []
    warnings: List[str] = []

    if args.command in ("all", "secrets"):
        lines, found = check_secrets(env, _split(args.names), _split(args.optional), args.encryption_key, args.hash_key)
        print("Secrets (presence only, values are never printed):")
        for line in lines:
            print(f"  {line}")
        problems += found
        if any(line.startswith("BILLING_SECRET_KEY: MISSING") for line in lines):
            warnings.append(REQUIRED_NOTE)

    if args.command in ("all", "heads"):
        try:
            head = check_single_head(Path(args.versions))
            print(f"Alembic: exactly one head ({head}) on the code being deployed.")
        except Refusal as exc:
            problems.append(str(exc))

    if args.command in ("all", "ci"):
        try:
            print(check_ci(args.repo, args.sha, env.get("GITHUB_TOKEN", ""), fetch, wait_seconds=args.ci_wait))
        except Refusal as exc:
            (warnings if args.ci == "warn" else problems).append(str(exc))

    for message in warnings:
        print(f"::warning::{message}")
    for message in problems:
        print(f"::error::{message}")
    if problems:
        print("::error::Pre-flight failed. Nothing on the server was touched; production is still on the old version.")
        return 1
    print("Pre-flight passed.")
    return 0


if __name__ == "__main__":
    sys.exit(run())
