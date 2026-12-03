"""Postgres cannot type a bound parameter that is used both as a bare SELECT-list value and in a comparison
("inconsistent types deduced for parameter $1: text versus character varying"). SQLite hides this, so guard the
shape statically: in an alembic migration, an INSERT ... SELECT must CAST its bound parameters, and a bound
parameter name must not be reused inside one statement."""
import ast
import re
from pathlib import Path

VERSIONS = Path(__file__).resolve().parent.parent / "alembic" / "versions"


def _text_statements(path):
    tree = ast.parse(path.read_text(encoding="utf8"))
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "text" and node.args
                and isinstance(node.args[0], (ast.Constant, ast.JoinedStr, ast.BinOp))):
            try:
                yield ast.literal_eval(node.args[0]) if isinstance(node.args[0], ast.Constant) else _join(node.args[0])
            except Exception:
                continue


def _join(node):
    if isinstance(node, ast.Constant):
        return str(node.value)
    if isinstance(node, ast.JoinedStr):
        return "".join(_join(v) if isinstance(v, ast.Constant) else "X" for v in node.values)
    if isinstance(node, ast.BinOp):
        return _join(node.left) + _join(node.right)
    return "X"


def _all():
    for p in sorted(VERSIONS.glob("*.py")):
        # implicit string concatenation is already one Constant by the parser
        for sql in _text_statements(p):
            yield p.name, sql


def find_problems(sql):
    problems = []
    names = re.findall(r"(?<![:\w]):([A-Za-z_]\w*)", sql)
    for n in sorted({n for n in names if names.count(n) > 1}):
        problems.append(f"parameter :{n} is used more than once")
    if re.search(r"INSERT\s+INTO", sql, re.I) and re.search(r"\bSELECT\s+(?:[^()]*?,\s*)?:[A-Za-z_]", sql, re.I):
        for m in re.finditer(r"SELECT\s+(.*?)\s+(?:FROM|WHERE)\b", sql, re.I | re.S):
            for item in re.split(r",(?![^()]*\))", m.group(1)):
                if re.fullmatch(r"\s*:[A-Za-z_]\w*\s*", item):
                    problems.append(f"bare bound parameter {item.strip()} in an INSERT ... SELECT list (wrap in CAST)")
    return problems


def test_migration_seed_sql_is_postgres_typeable():
    bad = [(f, p) for f, sql in _all() for p in find_problems(sql)]
    assert not bad, bad


def test_the_checker_catches_the_ci_failure():
    broken = ("INSERT INTO platform_settings (key, value) SELECT :key, :value "
              "WHERE NOT EXISTS (SELECT 1 FROM platform_settings WHERE key = :key)")
    assert find_problems(broken)
    fixed = ("INSERT INTO platform_settings (key, value) SELECT CAST(:key AS VARCHAR), CAST(:value AS TEXT) "
             "WHERE NOT EXISTS (SELECT 1 FROM platform_settings WHERE key = CAST(:key_chk AS VARCHAR))")
    assert find_problems(fixed) == []
