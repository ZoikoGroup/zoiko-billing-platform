"""
Local e2e launcher (test tooling only; no product code changes). Runs the app with uvicorn exactly like reset-backend.sh did,
but records every invitation link in a local file so a spec can open the "email" (SMTP is not configured locally).
Usage (from backend/): python ../frontend/e2e/e2e_server.py   (env: E2E_INVITE_LOG=<file>, E2E_API_PORT=8011)
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

import uvicorn  # noqa: E402

import app.main as main  # noqa: E402
from app.modules.auth import service as auth_service  # noqa: E402

LOG = os.environ.get("E2E_INVITE_LOG")
_orig = auth_service._send_invite_email


def _capture(db, user, actor, link):
    if LOG:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(f"{user.email}\t{link}\n")
    try:
        return _orig(db, user, actor, link)
    except Exception:  # noqa: BLE001
        return False


auth_service._send_invite_email = _capture

if __name__ == "__main__":
    uvicorn.run(main.app, host="127.0.0.1", port=int(os.environ.get("E2E_API_PORT", "8011")))
