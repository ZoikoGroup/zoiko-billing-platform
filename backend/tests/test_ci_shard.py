"""The CI gate is split across parallel jobs by scripts/ci_shard.py: every gate file must run in exactly one shard,
and nothing outside the gate (the informational ai_assistant suite) may slip in."""
from pathlib import Path

import pytest

from scripts import ci_shard

ROOT = Path(__file__).resolve().parent


def _gate():
    return ci_shard.gate_files(ROOT, [ROOT / "ai_assistant"])


@pytest.mark.parametrize("total", [1, 3, 8])
def test_every_gate_file_lands_in_exactly_one_shard(total):
    files = _gate()
    split = ci_shard.shards(files, total)
    flat = [p for shard in split for p in shard]
    assert sorted(flat) == sorted(files)
    assert len(flat) == len(set(flat))


def test_gate_excludes_ai_assistant_and_includes_subdirectories():
    files = _gate()
    assert not any("ai_assistant" in p.parts for p in files)
    assert any("privacy" in p.parts for p in files)
    assert Path(__file__).resolve() in [p.resolve() for p in files]


def test_split_is_balanced():
    split = ci_shard.shards(_gate(), 8)
    weights = [sum(p.stat().st_size for p in shard) for shard in split]
    assert max(weights) <= 1.5 * (sum(weights) / len(weights))


def test_cli_prints_one_shard(capsys):
    assert ci_shard.main(["2", "8", "--root", str(ROOT), "--exclude", str(ROOT / "ai_assistant")]) == 0
    lines = capsys.readouterr().out.splitlines()   # one path per line (a checkout path may contain spaces)
    assert lines and all(line.endswith(".py") for line in lines)
