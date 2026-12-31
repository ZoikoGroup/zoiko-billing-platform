"""Does a new migration keep the running version of the app working? (item 387)

During a deploy the old version still runs for a moment on the new database, and a rollback puts it back for longer. So a
migration may add things, but not take away, rename or tighten what the old version uses.

    python scripts/check_migration_safety.py          (from backend/; reads files only, no database)

Checked: every migration that is not already part of LIVE. Refused in upgrade(), on a table the same migration did not create:
  drop or rename a table or column, change a column's type, make a column required, add a required column without a server
  default, add a unique or check rule, and raw SQL that does any of these. SQL the script can't read is refused as well.

When one is really needed, the migration says why, next to the exact finding:
    MIGRATION_SAFETY_REASONS = {"drop_column invoices.old_note": "Unused since release X; no running version reads it."}
"""
import ast
import re
import sys
from pathlib import Path

VERSIONS = Path(__file__).resolve().parent.parent / "alembic" / "versions"
LIVE = "b7d2f6a4c8e1"            # this one and everything before it is in production; f4c8e2b6a0d3 and e7b3d9f1a4c8 are among them
MIN_REASON = 20
UNKNOWN = "?"

NAME = r'((?:"?\w+"?\.)?"?[\w?]+"?)'
ALTER = r"\bALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?" + NAME + r"\s+"
# In a raw ALTER TABLE each comma-separated action is looked at on its own.
ACTIONS = (
    ("drop_column", re.compile(r"^DROP\s+(?:COLUMN\s+)?(?:IF\s+EXISTS\s+)?(?!CONSTRAINT\b)" + NAME, re.I)),
    ("rename_table", re.compile(r"^RENAME\s+TO\s+" + NAME, re.I)),
    ("rename_column", re.compile(r"^RENAME\s+(?:COLUMN\s+)?(?!CONSTRAINT\b|TO\b)" + NAME + r"\s+TO\b", re.I)),
    ("change_type", re.compile(r"^ALTER\s+(?:COLUMN\s+)?" + NAME + r"\s+(?:SET\s+DATA\s+)?TYPE\b", re.I)),
    ("make_required", re.compile(r"^ALTER\s+(?:COLUMN\s+)?" + NAME + r"\s+SET\s+NOT\s+NULL", re.I)),
    ("add_rule", re.compile(r"^ADD\s+(?:CONSTRAINT\s+" + NAME + r"\s+)?(?:UNIQUE|CHECK|EXCLUDE|PRIMARY\s+KEY)\b", re.I)),
)
ADD_COLUMN = re.compile(r"^ADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?(?!CONSTRAINT\b|UNIQUE\b|CHECK\b|PRIMARY\b|FOREIGN\b|EXCLUDE\b)"
                        + NAME + r"\s+(.*)$", re.I | re.S)


def _plain(name) -> str:
    return (name or UNKNOWN).replace('"', "").split(".")[-1]


def _split(actions: str) -> list:
    """The actions of one ALTER TABLE: split on commas that are not inside brackets."""
    parts, depth, current = [], 0, ""
    for ch in actions:
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += ch
    return [p for p in parts + [current.strip()] if p]


def sql_findings(sql: str) -> list:
    """[(kind, table, detail)] for raw SQL."""
    sql = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S)
    sql = re.sub(r"\$(\w*)\$.*?\$\1\$", "''", sql, flags=re.S)                 # the body of a function is not run now
    out = []
    for statement in sql.split(";"):
        for m in re.finditer(r"\bDROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?" + NAME, statement, re.I):
            out.append(("drop_table", _plain(m.group(1)), ""))
        m = re.search(r"\bCREATE\s+UNIQUE\s+INDEX\s+(?:CONCURRENTLY\s+)?(?:IF\s+NOT\s+EXISTS\s+)?" + NAME + r"\s+ON\s+(?:ONLY\s+)?" + NAME,
                      statement, re.I)
        if m:
            out.append(("add_rule", _plain(m.group(2)), _plain(m.group(1))))
        m = re.search(ALTER + r"(.*)$", statement, re.I | re.S)
        if not m:
            continue
        table = _plain(m.group(1))
        for action in _split(m.group(2)):
            for kind, pattern in ACTIONS:
                hit = pattern.match(action)
                if hit:
                    out.append((kind, table, _plain(hit.group(1))))
                    break
            else:
                hit = ADD_COLUMN.match(action)
                if hit:
                    rest = hit.group(2)
                    if re.search(r"\bNOT\s+NULL\b", rest, re.I) and not re.search(r"\bDEFAULT\b", rest, re.I):
                        out.append(("add_required_column", table, _plain(hit.group(1))))
                    if re.search(r"\b(UNIQUE|CHECK)\b", rest, re.I):
                        out.append(("add_rule", table, _plain(hit.group(1))))
    return out


class _Reader(ast.NodeVisitor):
    def __init__(self, tree):
        self.findings, self.created, self.batch = [], set(), {}
        self.constants = {}
        for node in tree.body:
            pairs = []
            if isinstance(node, ast.Assign):
                pairs = [(t, node.value) for t in node.targets]
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                pairs = [(node.target, node.value)]
            for target, value in pairs:
                if isinstance(target, ast.Name):
                    self.constants[target.id] = value
                elif isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple):
                    self.constants.update({t.id: v for t, v in zip(target.elts, value.elts) if isinstance(t, ast.Name)})

    def text(self, node, depth=0):
        """The text of an expression, '?' for a part only known when it runs, None when nothing of it can be read."""
        if node is None or depth > 8:
            return None
        if isinstance(node, ast.Constant):
            return str(node.value)
        if isinstance(node, ast.JoinedStr):
            return "".join(self.text(v.value if isinstance(v, ast.FormattedValue) else v, depth + 1) or UNKNOWN for v in node.values)
        if isinstance(node, ast.Name) and node.id in self.constants:
            return self.text(self.constants[node.id], depth + 1)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = self.text(node.left, depth + 1), self.text(node.right, depth + 1)
            return None if left is None and right is None else (left or UNKNOWN) + (right or UNKNOWN)
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if name in ("text", "f", "DDL") and node.args:
                return self.text(node.args[0], depth + 1)
        return None

    def add(self, kind, table, detail=""):
        self.findings.append((kind, _plain(table), _plain(detail) if detail else ""))

    def visit_With(self, node):
        for item in node.items:
            call = item.context_expr
            if isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "batch_alter_table" and isinstance(item.optional_vars, ast.Name):
                self.batch[item.optional_vars.id] = self.text(call.args[0]) if call.args else None
        self.generic_visit(node)

    def visit_FunctionDef(self, node):
        if node.name != "downgrade":
            self.generic_visit(node)

    def visit_Call(self, node):
        self.generic_visit(node)
        if not isinstance(node.func, ast.Attribute):
            return
        owner, name = getattr(node.func.value, "id", None), node.func.attr
        kw = {k.arg: k.value for k in node.keywords}
        if name in ("execute", "exec_driver_sql"):
            arg = node.args[0] if node.args else kw.get("sqltext")
            sql = self.text(arg)
            if sql is None:
                # sa.select(...), table.update()...: it changes rows, not tables. A plain function may return any SQL.
                built = isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute) and arg.func.attr not in ("format", "join")
                if not built:
                    self.add("unreadable_sql", f"line_{node.lineno}")
            else:
                self.findings += sql_findings(sql)
            return
        in_batch = owner in self.batch
        if owner != "op" and not in_batch:
            return
        args = ([None] if in_batch else []) + list(node.args)
        table = self.batch[owner] if in_batch else None
        at = lambda i, key=None: self.text(args[i] if len(args) > i else kw.get(key))  # noqa: E731
        is_false = lambda n: isinstance(n, ast.Constant) and n.value is False            # noqa: E731
        is_true = lambda n: isinstance(n, ast.Constant) and n.value is True              # noqa: E731
        if name == "create_table":
            self.created.add(_plain(at(0, "table_name")))
        elif name == "drop_table":
            self.add("drop_table", at(0, "table_name"))
        elif name == "rename_table":
            self.add("rename_table", at(0, "old_table_name"), at(1, "new_table_name"))
        elif name == "drop_column":
            self.add("drop_column", table or at(0, "table_name"), at(1, "column_name"))
        elif name == "alter_column":
            table, column = table or at(0, "table_name"), at(1, "column_name")
            if "new_column_name" in kw:
                self.add("rename_column", table, column)
            if "type_" in kw:
                self.add("change_type", table, column)
            if "nullable" in kw and not is_true(kw["nullable"]):
                self.add("make_required", table, column)
        elif name == "add_column":
            table = table or at(0, "table_name")
            column = args[1] if len(args) > 1 else kw.get("column")
            if not isinstance(column, ast.Call):
                self.add("unreadable_column", table, f"line_{node.lineno}")
                return
            options = {k.arg: k.value for k in column.keywords}
            label = self.text(column.args[0]) if column.args else None
            default = options.get("server_default")
            has_default = default is not None and not (isinstance(default, ast.Constant) and default.value is None)
            if is_false(options.get("nullable")) and not has_default:
                self.add("add_required_column", table, label)
            if is_true(options.get("unique")):
                self.add("add_rule", table, label)
        elif name in ("create_unique_constraint", "create_check_constraint", "create_primary_key", "create_exclude_constraint"):
            self.add("add_rule", table or at(1, "table_name"), at(1 if in_batch else 0, "constraint_name"))
        elif name == "create_index" and is_true(kw.get("unique")):
            self.add("add_rule", table or at(1, "table_name"), at(1 if in_batch else 0, "index_name"))


def check_source(source: str) -> list:
    """The problems of one migration file, as sentences. Empty = safe."""
    tree = ast.parse(source)
    reader = _Reader(tree)
    reader.visit(tree)
    node = reader.constants.get("MIGRATION_SAFETY_REASONS")
    reasons = ast.literal_eval(node) if node is not None else {}
    found = {f"{kind} {table}{'.' + detail if detail else ''}" for kind, table, detail in reader.findings
             if table == UNKNOWN or table not in reader.created}
    problems = [f"{f}: the running version may still depend on this" for f in sorted(found - set(reasons))]
    problems += [f"{f}: the reason must be at least {MIN_REASON} characters" for f in sorted(found & set(reasons))
                 if len(str(reasons[f]).strip()) < MIN_REASON]
    problems += [f"{f}: a reason is given, but the migration doesn't do this" for f in sorted(set(reasons) - found)]
    return problems


def _revisions(folder: Path) -> dict:
    """revision -> (file, the revisions before it)"""
    out = {}
    for path in sorted(folder.glob("*.py")):
        reader = _Reader(ast.parse(path.read_text(encoding="utf-8")))
        if "revision" not in reader.constants:
            continue
        down = ast.literal_eval(reader.constants["down_revision"])
        out[ast.literal_eval(reader.constants["revision"])] = (path, (down,) if isinstance(down, str) else tuple(down or ()))
    return out


def new_migrations(folder: Path = VERSIONS, live: str = LIVE) -> list:
    revisions = _revisions(folder)
    if live not in revisions:
        raise SystemExit(f"{live} is not in {folder}")
    old, todo = set(), [live]
    while todo:
        rev = todo.pop()
        if rev not in old:
            old.add(rev)
            todo += revisions[rev][1]
    return [path for rev, (path, _down) in revisions.items() if rev not in old]


def main(folder: Path = VERSIONS, live: str = LIVE) -> int:
    bad, paths = 0, new_migrations(folder, live)
    for path in paths:
        for problem in check_source(path.read_text(encoding="utf-8")):
            bad += 1
            print(f"{path.name}: {problem}")
    print(f"{len(paths)} new migration(s) checked, {bad} problem(s).")
    if bad:
        print("Split the change over two releases, or give the reason in MIGRATION_SAFETY_REASONS (see this script's first lines).")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
