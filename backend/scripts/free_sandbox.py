"""One command for the free government sandboxes (HMRC VAT check, ABN Lookup, EU VIES).

    cd backend && python scripts/free_sandbox.py [HMRC] [ABN] [VIES]

With no argument it runs every service whose settings are present and skips the rest (a skip is not a pass). It only
sets the factory names and VENDOR_SANDBOX=1, then runs tests/test_vendor_contracts.py for those services. Secrets stay in
the environment: nothing is printed, written or recorded unless VENDOR_RECORD=1 is also set by the operator.
Names of the settings: docs/tax-implementation/vendors/FREE_SANDBOX_SETUP.md
"""
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
FACTORIES = {"HMRC": "tests.vendor_kits.http_transports:make_hmrc", "ABN": "tests.vendor_kits.http_transports:make_abn",
             "VIES": "tests.vendor_kits.http_transports:make_vies"}
NEEDS = {
    "HMRC": ("VENDOR_HMRC_BASE_URL", "VENDOR_HMRC_TOKEN_URL", "VENDOR_HMRC_CLIENT_ID", "VENDOR_HMRC_CLIENT_SECRET", "VENDOR_HMRC_TEST_VRN"),
    "ABN": ("VENDOR_ABN_BASE_URL", "VENDOR_ABN_GUID", "VENDOR_ABN_GUID_PARAM", "VENDOR_ABN_TEST_ABN"),
    "VIES": ("VENDOR_VIES_BASE_URL", "VENDOR_VIES_TEST_COUNTRY", "VENDOR_VIES_TEST_NUMBER"),
}


def missing(key, env):
    return [n for n in NEEDS[key] if not (env.get(n) or "").strip()]


def plan(argv, env):
    wanted = [a.upper() for a in argv] or list(FACTORIES)
    unknown = [a for a in wanted if a not in FACTORIES]
    if unknown:
        raise SystemExit(f"unknown service {unknown}; choose from {', '.join(FACTORIES)}")
    ready = [k for k in wanted if not missing(k, env)]
    return ready, {k: missing(k, env) for k in wanted if missing(k, env)}


def main(argv=None, env=None):
    argv = sys.argv[1:] if argv is None else argv
    env = dict(os.environ if env is None else env)
    ready, absent = plan(argv, env)
    for key, names in absent.items():
        print(f"{key}: NOT RUN, missing {', '.join(names)}")
    if not ready:
        print("Nothing to run. A skipped service is not a pass.")
        return 2
    env["VENDOR_SANDBOX"] = "1"
    for key in ready:
        env[f"VENDOR_FACTORY_{key}"] = FACTORIES[key]
    expr = " or ".join(ready)
    print("Running contract suite for: " + ", ".join(ready))
    return subprocess.call([sys.executable, "-m", "pytest", "tests/test_vendor_contracts.py", "-k", f"verification and ({expr})", "-q",
                            "-p", "no:cacheprovider"], cwd=BACKEND, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
