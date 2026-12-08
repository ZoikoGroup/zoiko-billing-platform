"""Print the test files of one CI shard of the release gate, one per line.

Usage: python scripts/ci_shard.py SHARD TOTAL [--root tests] [--exclude tests/ai_assistant]

The gate (`pytest tests/ --ignore=tests/ai_assistant`) used to run as one ~32 min step. CI now runs it as TOTAL
parallel jobs. Every file lands in exactly one shard (a file is never split, so per-file fixtures and module state
behave as before). Shards are balanced by file size, a cheap and stable stand-in for run time: largest file first,
each into the currently lightest shard. The split depends only on the file list, so every job computes the same one.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Sequence


def gate_files(root: Path, excludes: Sequence[Path]) -> List[Path]:
    excluded = [e.resolve() for e in excludes]
    files = []
    for path in sorted(root.rglob("test_*.py")):
        resolved = path.resolve()
        if any(resolved == e or e in resolved.parents for e in excluded):
            continue
        if "__pycache__" in path.parts:
            continue
        files.append(path)
    return files


def shards(files: Sequence[Path], total: int) -> List[List[Path]]:
    if total < 1:
        raise ValueError("total must be at least 1")
    bins: List[List[Path]] = [[] for _ in range(total)]
    weights = [0] * total
    # Largest first; ties broken by path so the result never depends on filesystem order.
    for path in sorted(files, key=lambda p: (-p.stat().st_size, p.as_posix())):
        lightest = min(range(total), key=lambda i: (weights[i], i))
        bins[lightest].append(path)
        weights[lightest] += max(path.stat().st_size, 1)
    return [sorted(b, key=lambda p: p.as_posix()) for b in bins]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("shard", type=int, help="1-based shard number")
    parser.add_argument("total", type=int)
    parser.add_argument("--root", default="tests")
    parser.add_argument("--exclude", action="append", default=None)
    args = parser.parse_args(argv)
    if not 1 <= args.shard <= args.total:
        parser.error("shard must be between 1 and total")
    excludes = [Path(e) for e in (args.exclude if args.exclude is not None else ["tests/ai_assistant"])]
    files = gate_files(Path(args.root), excludes)
    if not files:
        print("no test files found", file=sys.stderr)
        return 1
    for path in shards(files, args.total)[args.shard - 1]:
        print(path.as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main())
