"""The golden report read from the file CI writes (item 239, 30 Dec 2026).

Reads and checks the file and hands the values back to the form. It attaches nothing: the person confirms them there, and the
version is amended through the usual route with the usual checks. The file is what the person uploaded, not proof by itself, so
the CI run link stays part of the report for the checker to open."""
from __future__ import annotations

import json
import pathlib
import re
import subprocess
from typing import Optional

from app.core.exceptions import BadRequestException

SCHEMA = "zoiko.golden_report.v1"
MAX_BYTES = 1024 * 1024
_RUN = re.compile(r"^https://github\.com/[\w.-]+/[\w.-]+/actions/runs/\d+(?:/attempts/\d+)?$")
_ROOT = pathlib.Path(__file__).resolve().parent


def on_main(commit: str) -> Optional[bool]:
    """Whether the commit is on `main`, asked of this server's own git checkout (no network). None when it can't tell: no
    checkout, no copy of main, a shallow copy, or a commit it doesn't have."""
    def git(*args):
        return subprocess.run(["git", "-C", str(_ROOT), *args], capture_output=True, text=True, timeout=10, check=False)

    try:
        for ref in ("refs/remotes/origin/main", "refs/heads/main"):
            if git("rev-parse", "--verify", "--quiet", ref).returncode:
                continue
            code = git("merge-base", "--is-ancestor", commit, ref).returncode
            if code == 0:
                return True
            if code == 1:
                return None if git("rev-parse", "--is-shallow-repository").stdout.strip() != "false" else False
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def read(content: bytes, *, code: str, version: str) -> dict:
    """The form's values, for this rule-pack version."""
    if len(content) > MAX_BYTES:
        raise BadRequestException("The report is too large (at most 1 MB).")
    try:
        data = json.loads(content.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise BadRequestException("This is not a JSON file. Upload golden-report-<country>.json from the CI run.")
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise BadRequestException("This is not a golden report from CI. Upload golden-report-<country>.json from the CI run.")
    pack = data.get("pack") if isinstance(data.get("pack"), dict) else {}
    if (pack.get("code"), str(pack.get("version"))) != (code, str(version)):
        raise BadRequestException(f"This report is for {pack.get('code')} v{pack.get('version')}, not {code} v{version}.")
    commit = str(data.get("commit") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise BadRequestException("The report doesn't name the commit it ran on, so it can't be used.")
    counts = [data.get(k) for k in ("passed", "failed")]
    if not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in counts) or not str(data.get("suite") or "").strip():
        raise BadRequestException("The report is incomplete: it needs the suite and the numbers passed and failed.")
    where = on_main(commit)
    if where is False:
        raise BadRequestException(f"Commit {commit[:12]} is not on main. Use the report of a run whose commit was merged.")
    run = str(data.get("run_url") or "")
    return {"report": {"suite": str(data["suite"]).strip()[:255], "commit": commit, "passed": counts[0], "failed": counts[1],
                       "ci_run_url": run if _RUN.match(run) else None},
            "on_main": where, "warnings": [w for w in (
                None if where else "This server can't tell whether the commit is on main. Check it in GitHub before you attach the report.",
                None if _RUN.match(run) else "The report has no CI run link. Add it yourself.",
                f"{counts[1]} test{' has' if counts[1] == 1 else 's have'} failed: a report with failures can't be submitted." if counts[1] else None) if w]}
