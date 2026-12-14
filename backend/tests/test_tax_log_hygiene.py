"""D03-S03 / CL-S03: tax code never writes a secret or a raw tax identifier to a log line.

The vault permission and rotation evidence is people work (Security lead); this is the part code can prove:
a log call that interpolates a sensitive-looking argument fails the build, and secret_store logs error types only."""
import re
from pathlib import Path

TAX = Path(__file__).resolve().parents[1] / "app" / "modules" / "tax"
LOG = re.compile(r"\blogger\.(debug|info|warning|error|exception|critical)\(")
SENSITIVE = re.compile(r"\b(secret|password|passwd|token|api_key|credential|credentials|tax_id|identifier|"
                       r"gstin|vat_number|raw_value|plaintext|content|payload|body|response)\b", re.I)


def _log_calls():
    for p in sorted(TAX.glob("*.py")):
        lines = p.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if LOG.search(line):
                call = " ".join(lines[i:i + 4])
                # Only the arguments after the format string matter; strip string literals first.
                yield p.name, i + 1, re.sub(r"(\"[^\"]*\"|'[^']*')", "", call)


def test_no_log_call_interpolates_a_sensitive_argument():
    bad = [(f, n) for f, n, args in _log_calls() if SENSITIVE.search(args.split("(", 1)[1].split(")")[0])]
    assert not bad, bad


def test_secret_store_logs_error_types_not_messages():
    text = (TAX / "secret_store.py").read_text(encoding="utf-8")
    for line in text.splitlines():
        if LOG.search(line) and "Secret" in line and "exc" in line:
            assert "type(exc).__name__" in line, line
