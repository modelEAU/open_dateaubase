"""Set up a new install as organization ``modelEAU`` and enter the demo data.

    python -m open_dateaubase.demo --api-url http://api:8000/api/v1 \\
        --setup-code-file uploads/.setup_code --token-file uploads/.dev_service_token

The admin's credentials come from ``DEMO_ADMIN_EMAIL`` and ``DEMO_ADMIN_PASSWORD``.
On an install that is already set up, the admin signs in instead; a demo that is
already there and a token file that still signs in are left as they are.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import httpx

from open_dateaubase.client import APIError, DateaubaseClient
from open_dateaubase.demo import load

ORGANIZATION = "modelEAU"


def _wait_for(client: DateaubaseClient, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while True:
        try:
            client.health.get()
            return
        except (httpx.HTTPError, OSError):
            if time.monotonic() > deadline:
                raise
            time.sleep(2)


def _sign_in(api_url: str, code_file: Path, email: str, password: str) -> str:
    with DateaubaseClient(api_url) as anonymous:
        _wait_for(anonymous, 120)
        if anonymous.setup.needed():
            code = code_file.read_text(encoding="utf-8").strip()
            reply = anonymous.setup.complete(code, email, "Demo", "Admin", password, ORGANIZATION)
            print(f"Set up organization {ORGANIZATION} with admin {email}.")
        else:
            reply = anonymous.auth.login(email, password)
    return reply["access_token"]


def _token_works(api_url: str, path: Path) -> bool:
    if not path.is_file():
        return False
    with DateaubaseClient(api_url, token=path.read_text(encoding="utf-8").strip()) as client:
        try:
            client.auth.me()
        except APIError as exc:
            if exc.status_code == 401:
                return False
            raise
    return True


def _write_token(client: DateaubaseClient, path: Path) -> None:
    path.unlink(missing_ok=True)
    token = client.org.create_service_token("dev auto-login")["token"]
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(token)
    print(f"Wrote a service token of {ORGANIZATION} to {path}.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Set up a new install and enter the demo data.")
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--setup-code-file", type=Path, required=True)
    parser.add_argument("--token-file", type=Path, help="where to write a service token of the organization")
    args = parser.parse_args(argv)

    email, password = os.environ.get("DEMO_ADMIN_EMAIL"), os.environ.get("DEMO_ADMIN_PASSWORD")
    if not email or not password:
        print("Set DEMO_ADMIN_EMAIL and DEMO_ADMIN_PASSWORD.", file=sys.stderr)
        return 1

    token = _sign_in(args.api_url, args.setup_code_file, email, password)
    with DateaubaseClient(args.api_url, token=token, timeout=300.0) as client:
        print("Loaded the demo data." if load(client) else "The demo data is already there.")
        if args.token_file and not _token_works(args.api_url, args.token_file):
            _write_token(client, args.token_file)
    return 0


if __name__ == "__main__":
    sys.exit(main())
