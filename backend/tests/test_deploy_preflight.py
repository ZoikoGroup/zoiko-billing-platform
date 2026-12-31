"""Deploy pre-flight (scripts/deploy_preflight.py), the deploy workflows' structure and /ready's schema report.

The 4 Dec 2026 incident: the key check ran on the server AFTER the code was replaced. These tests pin the new order:
everything is checked on the runner first, and the server script can roll back before the migration commits."""
import base64
import importlib.util
import os
import re
import runpy
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml

BACKEND = Path(__file__).resolve().parent.parent
REPO = BACKEND.parent
WORKFLOWS = REPO / ".github" / "workflows"

_spec = importlib.util.spec_from_file_location("deploy_preflight", BACKEND / "scripts" / "deploy_preflight.py")
pf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pf)

GOOD_KEY = base64.urlsafe_b64encode(b"k" * 32).decode()
GOOD_ENV = {"TAX_IDENTIFIER_ENCRYPTION_KEY": GOOD_KEY, "TAX_IDENTIFIER_HASH_KEY": "h" * 40, "BILLING_SECRET_KEY": "s" * 30}


# ── secrets ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_secrets_ok_and_report_never_contains_a_value():
    lines, problems = pf.check_secrets(GOOD_ENV)
    assert problems == []
    joined = "\n".join(lines)
    assert "SET" in joined and GOOD_KEY not in joined and "h" * 40 not in joined


@pytest.mark.parametrize("missing", ["TAX_IDENTIFIER_ENCRYPTION_KEY", "TAX_IDENTIFIER_HASH_KEY"])
def test_missing_required_secret_is_refused(missing):
    env = {k: v for k, v in GOOD_ENV.items() if k != missing}
    lines, problems = pf.check_secrets(env)
    assert any(missing in p for p in problems)
    assert f"{missing}: MISSING (required)" in lines


def test_whitespace_only_secret_counts_as_missing():
    _, problems = pf.check_secrets({**GOOD_ENV, "TAX_IDENTIFIER_HASH_KEY": "   "})
    assert problems


def test_encryption_key_must_be_a_fernet_key_and_is_never_echoed():
    bad = "not-a-fernet-key"
    _, problems = pf.check_secrets({**GOOD_ENV, "TAX_IDENTIFIER_ENCRYPTION_KEY": bad})
    assert any("Fernet" in p for p in problems)
    assert not any(bad in p for p in problems)


def test_encryption_and_hash_key_must_differ():
    _, problems = pf.check_secrets({**GOOD_ENV, "TAX_IDENTIFIER_HASH_KEY": GOOD_KEY})
    assert any("different" in p for p in problems)


def test_missing_billing_secret_key_is_only_a_warning(capsys):
    env = {k: v for k, v in GOOD_ENV.items() if k != "BILLING_SECRET_KEY"}
    code = pf.run(["secrets"], env=env)
    out = capsys.readouterr().out
    assert code == 0 and "::warning::" in out and "BILLING_SECRET_KEY: MISSING" in out


def test_run_secrets_failure_exits_1_and_says_production_untouched(capsys):
    code = pf.run(["secrets"], env={})
    out = capsys.readouterr().out
    assert code == 1 and "production is still on the old version" in out


# ── alembic heads ──────────────────────────────────────────────────────────────────────────────────────────────────
def _write(dir_, name, rev, down):
    down_src = "None" if down is None else repr(down)
    (dir_ / f"{name}.py").write_text(textwrap.dedent(f'''
        revision = "{rev}"
        down_revision = {down_src}
    '''), encoding="utf-8")


def test_real_migrations_have_exactly_one_head():
    head = pf.check_single_head(BACKEND / "alembic" / "versions")
    assert head == "b5d7f9a1c3e6" or len(head) == 12


def test_two_heads_are_refused(tmp_path):
    _write(tmp_path, "a", "aaa", None)
    _write(tmp_path, "b", "bbb", "aaa")
    _write(tmp_path, "c", "ccc", "aaa")
    with pytest.raises(pf.Refusal) as exc:
        pf.check_single_head(tmp_path)
    assert "2 heads" in str(exc.value) and "bbb" in str(exc.value) and "ccc" in str(exc.value)


def test_merge_migration_closes_the_fork(tmp_path):
    _write(tmp_path, "a", "aaa", None)
    _write(tmp_path, "b", "bbb", "aaa")
    _write(tmp_path, "c", "ccc", "aaa")
    _write(tmp_path, "m", "mmm", ("bbb", "ccc"))
    assert pf.check_single_head(tmp_path) == "mmm"


def test_missing_parent_and_duplicate_ids_are_refused(tmp_path):
    _write(tmp_path, "a", "aaa", "zzz")
    with pytest.raises(pf.Refusal, match="do not exist"):
        pf.check_single_head(tmp_path)
    _write(tmp_path, "b", "aaa", None)
    with pytest.raises(pf.Refusal, match="duplicate revision id"):
        pf.check_single_head(tmp_path)


def test_empty_versions_dir_is_refused(tmp_path):
    with pytest.raises(pf.Refusal):
        pf.check_single_head(tmp_path)


# ── CI status ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _runs(*pairs):
    return {"check_runs": [{"name": n, "status": s, "conclusion": c} for n, s, c in pairs]}


GREEN = _runs(("backend-tests", "completed", "success"), ("frontend-tests", "completed", "success"))


def _fetch(table):
    def fetch(url, token):
        for key, value in table.items():
            if key in url:
                if isinstance(value, Exception):
                    raise value
                return value
        raise AssertionError(f"unexpected url {url}")
    return fetch


def test_ci_green_on_the_commit_itself():
    note = pf.check_ci("o/r", "a" * 40, "t", _fetch({"/commits/" + "a" * 40 + "/check-runs": GREEN}))
    assert "CI green" in note


def test_ci_failure_refuses():
    bad = _runs(("backend-tests", "completed", "failure"), ("frontend-tests", "completed", "success"))
    with pytest.raises(pf.Refusal, match="not green"):
        pf.check_ci("o/r", "a" * 40, "t", _fetch({"check-runs": bad}))


def test_unfinished_ci_refuses():
    running = _runs(("backend-tests", "in_progress", None), ("frontend-tests", "completed", "success"))
    with pytest.raises(pf.Refusal, match="not finished"):
        pf.check_ci("o/r", "a" * 40, "t", _fetch({"check-runs": running}))


def test_merge_commit_is_judged_by_the_pull_request_head():
    merge, head = "m" * 40, "p" * 40
    table = {
        f"/commits/{merge}/check-runs": _runs(),
        f"/commits/{head}/check-runs": GREEN,
        f"/commits/{merge}": {"parents": [{"sha": "b" * 40}, {"sha": head}]},
    }
    # the order of the keys matters for the substring lookup: check-runs urls first
    note = pf.check_ci("o/r", merge, "t", _fetch(table))
    assert "pull request head" in note


def test_no_runs_and_not_a_merge_commit_is_refused_as_unknown():
    table = {"/check-runs": _runs(), f"/commits/{'a' * 40}": {"parents": [{"sha": "b" * 40}]}}
    with pytest.raises(pf.Refusal, match="unknown"):
        pf.check_ci("o/r", "a" * 40, "t", _fetch(table))


def test_network_error_fails_closed():
    import urllib.error

    with pytest.raises(pf.Refusal, match="unknown is not green"):
        pf.check_ci("o/r", "a" * 40, "t", _fetch({"check-runs": urllib.error.URLError("boom")}))


def test_missing_token_fails_closed():
    with pytest.raises(pf.Refusal):
        pf.check_ci("o/r", "a" * 40, "", _fetch({}))


def test_staging_ci_failure_is_only_a_warning(capsys, tmp_path):
    _write(tmp_path, "a", "aaa", None)
    code = pf.run(["ci", "--repo", "o/r", "--sha", "a" * 40, "--ci", "warn"], env={"GITHUB_TOKEN": "t"},
                  fetch=_fetch({"check-runs": _runs(("backend-tests", "completed", "failure"),
                                                    ("frontend-tests", "completed", "success"))}))
    assert code == 0 and "::warning::" in capsys.readouterr().out


# ── workflow structure ─────────────────────────────────────────────────────────────────────────────────────────────
def _load(name):
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _script(workflow):
    step = [s for s in workflow["jobs"]["deploy"]["steps"] if str(s.get("uses", "")).startswith("appleboy/ssh-action")][0]
    return step["with"]["script"]


@pytest.mark.parametrize("name", ["ci.yml", "deploy.yml", "deploy-staging.yml"])
def test_workflow_yaml_parses(name):
    assert isinstance(_load(name), dict)


@pytest.mark.parametrize("name", ["deploy.yml", "deploy-staging.yml"])
def test_deploy_job_waits_for_preflight_and_preflight_runs_the_script(name):
    wf = _load(name)
    assert wf["jobs"]["deploy"]["needs"] == "preflight"
    runs = " ".join(str(s.get("run", "")) for s in wf["jobs"]["preflight"]["steps"])
    assert "deploy_preflight.py all" in runs
    assert any(str(s.get("uses", "")).startswith("actions/checkout") for s in wf["jobs"]["preflight"]["steps"])


def test_production_preflight_checks_the_three_secrets_by_name_only():
    step = [s for s in _load("deploy.yml")["jobs"]["preflight"]["steps"] if "run" in s][0]
    assert set(step["env"]) >= {"TAX_IDENTIFIER_ENCRYPTION_KEY", "TAX_IDENTIFIER_HASH_KEY", "BILLING_SECRET_KEY", "GITHUB_TOKEN"}


@pytest.mark.parametrize("name", ["deploy.yml", "deploy-staging.yml"])
def test_server_script_checks_keys_and_records_rollback_target_before_resetting(name):
    s = _script(_load(name))
    key_check = s.index("TAX_IDENTIFIER_ENCRYPTION_KEY:?") if name == "deploy.yml" else s.index("STAGING_TAX_IDENTIFIER_ENCRYPTION_KEY:?")
    first_sync = s.index("git_sync_to_main\n") if name == "deploy.yml" else s.index('sync_checkout "$BASE/backend-app"\n')
    assert key_check < first_sync
    assert "PREV_BACKEND_SHA" in s and "trap on_exit EXIT" in s
    assert s.index("PREV_BACKEND_SHA=\"$(") < first_sync or name == "deploy-staging.yml"


def test_production_script_no_longer_falls_back_to_hand_edited_env_keys():
    s = _script(_load("deploy.yml"))
    assert "TAX_KEYS_MISSING" not in s and "keep the existing" not in s.lower()


def test_production_rollback_only_before_the_migration_commits():
    s = _script(_load("deploy.yml"))
    pre = re.search(r"synced\|env\|pip\|premigrate\)(.*?);;", s, re.S).group(1)
    assert "git reset --hard \"$PREV_BACKEND_SHA\"" in pre
    post = re.search(r"migrated\|restarted\)(.*?);;", s, re.S).group(1)
    assert "reset --hard" not in post and "nothing was rolled back" in post.lower()
    assert s.index("PHASE=migrated") > s.index("alembic upgrade head")


def test_production_smoke_test_runs_after_restart_and_checks_ready_revision_and_login():
    s = _script(_load("deploy.yml"))
    assert s.index("PHASE=restarted") > s.index("sudo systemctl restart zoiko-billing-backend")
    assert "/ready" in s and "EXPECTED_HEAD" in s and "/api/auth/login" in s and '4[0-9][0-9]' in s
    assert s.index("PHASE=backend_done") > s.index("/api/auth/login")


@pytest.mark.parametrize("name", ["deploy.yml", "deploy-staging.yml"])
def test_smoke_test_port_is_discovered_instead_of_requiring_a_variable(name):
    """The port comes from backend/scripts/backend_port.sh (variable, unit, .env, then listening socket),
    so a deploy no longer fails just because BACKEND_HEALTH_PORT was never configured."""
    assert "scripts/backend_port.sh" in _script(_load(name))
    assert (BACKEND / "scripts" / "backend_port.sh").is_file()


@pytest.mark.parametrize("name", ["deploy.yml", "deploy-staging.yml"])
def test_smoke_test_waits_by_time_and_the_ssh_step_allows_for_it(name):
    """Dec 2026: 12 quick attempts gave up while the workers were still starting, so no deploy finished."""
    s = _script(_load(name))
    assert "DEADLINE=$((SECONDS + 240))" in s and 'while [ "$SECONDS" -lt "$DEADLINE" ]' in s
    assert "for i in 1 2 3" not in s
    step = [x for x in _load(name)["jobs"]["deploy"]["steps"] if str(x.get("uses", "")).startswith("appleboy/ssh-action")][0]
    assert step["with"]["command_timeout"] == "20m"


def test_production_server_script_stays_under_githubs_expression_limit():
    assert len(_script(_load("deploy.yml"))) < 21000


@pytest.mark.parametrize("env, expected", [(None, 120), ("", 120), ("90", 90)])
def test_gunicorn_worker_timeout_is_set_in_the_repo(monkeypatch, env, expected):
    monkeypatch.delenv("GUNICORN_TIMEOUT", raising=False)
    if env is not None:
        monkeypatch.setenv("GUNICORN_TIMEOUT", env)
    assert runpy.run_path(str(BACKEND / "gunicorn.conf.py"))["timeout"] == expected
    assert "--timeout \"${GUNICORN_TIMEOUT:-120}\"" in (BACKEND / "scripts" / "start_server.sh").read_text(encoding="utf-8")


@pytest.mark.skipif(sys.platform == "win32", reason="gunicorn does not run on Windows")
def test_gunicorn_picks_the_config_up_without_being_told(monkeypatch):
    """The production unit may start gunicorn directly, so the file must load from the working directory alone."""
    from gunicorn.app.wsgiapp import WSGIApplication

    monkeypatch.delenv("GUNICORN_TIMEOUT", raising=False)
    monkeypatch.delenv("GUNICORN_CMD_ARGS", raising=False)
    monkeypatch.chdir(BACKEND)
    monkeypatch.setattr(sys, "argv", ["gunicorn", "app.main:app"])
    assert WSGIApplication().cfg.timeout == 120


def test_ci_runs_the_graph_guard_before_installing_dependencies():
    steps = _load("ci.yml")["jobs"]["backend-checks"]["steps"]
    names = [s.get("name", "") for s in steps]
    guard = next(i for i, n in enumerate(names) if n.startswith("Migration graph guard"))
    install = names.index("Install dependencies")
    assert guard < install and "deploy_preflight.py heads" in steps[guard]["run"]


def test_workflows_contain_no_literal_secret_values():
    for name in ("deploy.yml", "deploy-staging.yml"):
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        assert not re.search(r"sk_(live|test)_[A-Za-z0-9]{10,}", text)
        assert not re.search(r"gAAAA[A-Za-z0-9_\-]{20,}", text)


def test_code_head_is_read_once_but_a_failure_is_retried(monkeypatch):
    from app.core import schema_revision

    answers = [None, "abc"]
    calls = []
    monkeypatch.setattr(schema_revision, "_code_head", None)
    monkeypatch.setattr(schema_revision, "_read_code_head", lambda: calls.append(1) or answers[len(calls) - 1])
    assert [schema_revision.code_head() for _ in range(4)] == [None, "abc", "abc", "abc"]
    assert len(calls) == 2


# ── /ready reports the schema revision ─────────────────────────────────────────────────────────────────────────────
def test_ready_reports_database_revision_and_code_head(monkeypatch):
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import StaticPool

    from app.core import schema_revision
    from app.main import app

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    head = schema_revision.code_head()
    assert head
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conn.execute(text("INSERT INTO alembic_version VALUES (:v)"), {"v": head})
    assert schema_revision.schema_status(engine) == {"current": head, "head": head, "up_to_date": True}
    with engine.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = 'oldrev'"))
    status = schema_revision.schema_status(engine)
    assert status["current"] == "oldrev" and status["up_to_date"] is False

    import app.database as database

    monkeypatch.setattr(database, "check_connection", lambda: True)
    monkeypatch.setattr(database, "engine", engine)
    body = TestClient(app).get("/ready").json()
    assert body["status"] == "ready" and body["schema"]["head"] == head and body["schema"]["current"] == "oldrev"


def test_database_revision_is_none_without_the_table():
    from sqlalchemy import create_engine

    from app.core import schema_revision

    assert schema_revision.database_revision(create_engine("sqlite://")) is None


@pytest.mark.parametrize("name", ["deploy.yml", "deploy-staging.yml"])
def test_server_script_holds_no_github_expression_so_the_21000_char_limit_cannot_reject_the_workflow(name):
    """GitHub refuses a workflow ("Exceeded max expression length 21000") when a string containing a ${{ }} expression
    is longer than 21000 characters. The pre-flight change hit this on 7 Dec; values reach the script through env:."""
    s = _script(_load(name))
    assert "${{" not in s
    assert len(s) < 21000
    # The step that runs the server script (the first ssh-action step; a port wait may run before it).
    port_env = [
        s for s in _load(name)["jobs"]["deploy"]["steps"] if str(s.get("uses", "")).startswith("appleboy/ssh-action")
    ][0]
    if name == "deploy.yml":
        assert "BACKEND_HEALTH_PORT" in port_env["env"] and "BACKEND_HEALTH_PORT" in port_env["with"]["envs"]


# ── waiting for CI started by the same push ──────────────────────────────────
class _Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def _sequence(*responses):
    calls = {"n": 0}

    def fetch(url, token):
        value = responses[min(calls["n"], len(responses) - 1)]
        calls["n"] += 1
        return value
    return fetch


def test_running_ci_is_waited_for_until_green():
    running = _runs(("backend-tests", "in_progress", None), ("frontend-tests", "completed", "success"))
    clock = _Clock()
    note = pf.check_ci("o/r", "a" * 40, "t", _sequence(running, running, GREEN),
                       wait_seconds=3600, poll_seconds=30, sleep=clock.sleep, clock=clock)
    assert "CI green" in note
    assert clock.sleeps == [30, 30]


def test_running_ci_that_turns_red_refuses_without_waiting_further():
    running = _runs(("backend-tests", "in_progress", None), ("frontend-tests", "completed", "success"))
    red = _runs(("backend-tests", "completed", "failure"), ("frontend-tests", "completed", "success"))
    clock = _Clock()
    with pytest.raises(pf.Refusal, match="concluded failure"):
        pf.check_ci("o/r", "a" * 40, "t", _sequence(running, red),
                    wait_seconds=3600, poll_seconds=30, sleep=clock.sleep, clock=clock)
    assert clock.sleeps == [30]


def test_ci_still_running_after_the_wait_refuses():
    running = _runs(("backend-tests", "in_progress", None), ("frontend-tests", "completed", "success"))
    clock = _Clock()
    with pytest.raises(pf.Refusal, match="not finished") as exc:
        pf.check_ci("o/r", "a" * 40, "t", _sequence(running),
                    wait_seconds=120, poll_seconds=30, sleep=clock.sleep, clock=clock)
    assert sum(clock.sleeps) <= 120


def test_runs_not_registered_yet_get_only_a_short_grace():
    sha = "a" * 40
    clock = _Clock()
    table = {"/check-runs": _runs(), f"/commits/{sha}": {"parents": [{"sha": "b" * 40}]}}
    with pytest.raises(pf.Refusal, match="unknown"):
        pf.check_ci("o/r", sha, "t", _fetch(table), wait_seconds=3600, absent_grace_seconds=180,
                    poll_seconds=30, sleep=clock.sleep, clock=clock)
    assert sum(clock.sleeps) <= 180


def test_cli_passes_ci_wait(monkeypatch, capsys, tmp_path):
    seen = {}

    def fake_check_ci(repo, sha, token, fetch, wait_seconds=0, **_):
        seen["wait"] = wait_seconds
        return "CI green on aaaaaaa"
    monkeypatch.setattr(pf, "check_ci", fake_check_ci)
    assert pf.run(["ci", "--repo", "o/r", "--sha", "a" * 40, "--ci-wait", "3600"], env={"GITHUB_TOKEN": "t"}) == 0
    assert seen["wait"] == 3600


# ── duplicate CI runs of the same commit (branch push + pull request) ─────────
def test_one_green_run_proves_the_commit_while_a_duplicate_still_runs():
    runs = _runs(("backend-tests", "completed", "success"), ("backend-tests", "in_progress", None),
                 ("frontend-tests", "completed", "success"), ("frontend-tests", "completed", "success"))
    assert "CI green" in pf.check_ci("o/r", "a" * 40, "t", _fetch({"check-runs": runs}))


def test_a_failed_duplicate_still_refuses():
    runs = _runs(("backend-tests", "completed", "success"), ("backend-tests", "completed", "failure"),
                 ("frontend-tests", "completed", "success"))
    with pytest.raises(pf.Refusal, match="concluded failure"):
        pf.check_ci("o/r", "a" * 40, "t", _fetch({"check-runs": runs}))


def test_a_cancelled_duplicate_is_ignored():
    runs = _runs(("backend-tests", "completed", "cancelled"), ("backend-tests", "completed", "success"),
                 ("frontend-tests", "completed", "success"))
    assert "CI green" in pf.check_ci("o/r", "a" * 40, "t", _fetch({"check-runs": runs}))


def test_only_cancelled_runs_refuse():
    runs = _runs(("backend-tests", "completed", "cancelled"), ("frontend-tests", "completed", "success"))
    with pytest.raises(pf.Refusal, match="cancelled"):
        pf.check_ci("o/r", "a" * 40, "t", _fetch({"check-runs": runs}))


def test_ci_required_backend_check_covers_every_gate_shard():
    jobs = _load("ci.yml")["jobs"]
    summary = jobs["backend-tests"]
    assert set(summary["needs"]) == {"backend-checks", "backend-gate"}
    assert summary["if"] == "${{ !cancelled() }}"
    shards = jobs["backend-gate"]["strategy"]["matrix"]["shard"]
    run = "\n".join(s.get("run", "") for s in jobs["backend-gate"]["steps"])
    assert f"ci_shard.py ${{{{ matrix.shard }}}} {len(shards)}" in run
    assert shards == list(range(1, len(shards) + 1))


def _timed(*rows):
    return {"check_runs": [{"name": n, "status": s, "conclusion": c, "started_at": t} for n, s, c, t in rows]}


FRONT_OK = ("frontend-tests", "completed", "success", "2026-12-08T08:58:58Z")


def test_red_run_superseded_by_a_newer_green_run_passes():
    # 8 Dec 2026: the cancelled push run's summary job went red at 08:58:51; the PR run went green later.
    runs = _timed(("backend-tests", "completed", "failure", "2026-12-08T08:58:51Z"),
                  ("backend-tests", "completed", "success", "2026-12-08T09:12:00Z"), FRONT_OK)
    assert "CI green" in pf.check_ci("o/r", "a" * 40, "t", _fetch({"check-runs": runs}))


def test_red_run_with_a_newer_run_still_going_is_waited_for():
    runs = _timed(("backend-tests", "completed", "failure", "2026-12-08T08:58:51Z"),
                  ("backend-tests", "in_progress", None, "2026-12-08T08:58:58Z"), FRONT_OK)
    with pytest.raises(pf.Pending, match="not finished"):
        pf._check_ci_once("o/r", "a" * 40, "t", _fetch({"check-runs": runs}), pf.REQUIRED_CHECKS)


def test_newer_red_run_beats_an_older_green_one():
    runs = _timed(("backend-tests", "completed", "success", "2026-12-08T08:00:00Z"),
                  ("backend-tests", "completed", "failure", "2026-12-08T09:00:00Z"), FRONT_OK)
    with pytest.raises(pf.Refusal, match="concluded failure"):
        pf.check_ci("o/r", "a" * 40, "t", _fetch({"check-runs": runs}))


# ── UK Part D, D7: the Stripe Connect webhook signing secret ─────────────────────────────────────────────────────────

def _ssh_step(name):
    return [s for s in _load(name)["jobs"]["deploy"]["steps"] if str(s.get("uses", "")).startswith("appleboy/ssh-action")][0]


def test_production_passes_the_connect_webhook_secret_like_the_connect_client_id():
    step = _ssh_step("deploy.yml")
    assert step["env"]["STRIPE_WEBHOOK_CONNECT_SECRET"] == "${{ secrets.STRIPE_WEBHOOK_CONNECT_SECRET }}"
    assert "STRIPE_WEBHOOK_CONNECT_SECRET" in step["with"]["envs"].split(",")
    s = _script(_load("deploy.yml"))
    loop = s[s.index("for KEY in STRIPE_CONNECT_CLIENT_ID STRIPE_WEBHOOK_CONNECT_SECRET; do"):]
    loop = loop[:loop.index("done\n")]
    assert '[ -n "${!KEY:-}" ] || continue' in loop                                       # written only when set
    assert 'sed -i "/^${KEY}=/d" "$ENV_FILE"' in loop and "printf '%s=%s\\n' \"$KEY\" \"${!KEY}\" >> \"$ENV_FILE\"" in loop
    assert 'echo "$KEY written' in loop and 'echo "${!KEY}' not in loop                    # the name, never the value
    assert not re.search(r"echo[^\n]*\$\{?STRIPE_WEBHOOK_CONNECT_SECRET", s)              # the value is never printed
    unset = s[s.index("unset PLATFORM_STRIPE_SECRET_KEY"):]
    assert "STRIPE_WEBHOOK_CONNECT_SECRET" in unset[:unset.index("# ──")]
    assert s.index("for KEY in STRIPE_CONNECT_CLIENT_ID") < s.index("unset PLATFORM_STRIPE_SECRET_KEY")


def test_staging_passes_its_own_connect_webhook_secret_only_when_set():
    step = _ssh_step("deploy-staging.yml")
    assert step["env"]["STAGING_STRIPE_WEBHOOK_CONNECT_SECRET"] == "${{ secrets.STAGING_STRIPE_WEBHOOK_CONNECT_SECRET }}"
    assert "STAGING_STRIPE_WEBHOOK_CONNECT_SECRET" in step["with"]["envs"].split(",")
    s = _script(_load("deploy-staging.yml"))
    assert 'if [ -n "${STAGING_STRIPE_WEBHOOK_CONNECT_SECRET:-}" ]; then\n' in s
    assert 'set_env STRIPE_WEBHOOK_CONNECT_SECRET "$STAGING_STRIPE_WEBHOOK_CONNECT_SECRET"' in s
    assert "unset STAGING_STRIPE_WEBHOOK_CONNECT_SECRET" in s
    assert not re.search(r"echo[^\n]*STAGING_STRIPE_WEBHOOK_CONNECT_SECRET", s)
    assert "secrets.STRIPE_WEBHOOK_CONNECT_SECRET" not in (WORKFLOWS / "deploy-staging.yml").read_text(encoding="utf-8")


@pytest.mark.parametrize("answers,code", [("401", "401"), ("503 503 401", "401"), ("500 401", "500"), ("503 500", "500"), ("503 503 503 503 503", "503")])
def test_smoke_login_asks_again_only_while_the_server_is_busy(answers, code, tmp_path):
    """scripts/smoke_login.sh with a pretend curl. Only 503 is asked again, and not for ever; a 500 counts at once."""
    bash = shutil.which("bash")
    if not bash or "system32" in bash.lower():
        pytest.skip("no usable bash")
    (tmp_path / "answers").write_text("\n".join(answers.split()) + "\n", newline="\n")
    shutil.copy(BACKEND / "scripts" / "smoke_login.sh", tmp_path / "smoke_login.sh")
    stubs = "curl() { head -n1 answers; tail -n +2 answers > left; mv left answers; }; sleep() { SECONDS=$((SECONDS + 40)); }; export -f curl sleep; "
    r = subprocess.run([bash, "-c", stubs + "bash smoke_login.sh http://x"], cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert r.stdout == code, r.stderr


@pytest.mark.parametrize("name", ["deploy.yml", "deploy-staging.yml"])
def test_the_tax_worker_starts_only_when_the_backend_answers(name):
    """Item 384: loading both at once slowed the backend while every browser waited. A worker that fails still fails the deploy."""
    s = _script(_load(name))
    restart = s.index("sudo systemctl restart \"$WORKER_UNIT\"")
    assert s.count("sudo systemctl restart \"$WORKER_UNIT\"") == 1
    assert s.index("smoke_login.sh") < restart < s.index("PHASE=backend_done")
    assert "exit 1" in s[restart:s.index("PHASE=backend_done")]


@pytest.mark.parametrize("name", ["deploy.yml", "deploy-staging.yml"])
def test_both_deploys_use_the_smoke_login_script(name):
    assert "bash scripts/smoke_login.sh" in _script(_load(name))
