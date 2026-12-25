"""Time the existing and the rollup routes over HTTP against a database filled by ``load``.

``python -m spikes.timeseries_scale.bench postgres --out results.json``
"""

from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from spikes.timeseries_scale import engines, load

PORT = 18080
BASE = f"http://127.0.0.1:{PORT}/api/v1"
START = datetime(2025, 3, 1)


def _serve(platform) -> subprocess.Popen:
    env = {
        **os.environ,
        "DB_PLATFORM": platform, "DB_HOST": "127.0.0.1", "DB_PORT": str(engines.PORTS[platform]), "DB_NAME": load.DB,
        "DB_USER": engines.LOGIN, "DB_PASSWORD": engines.PASSWORD, "DB_TRUST_SERVER_CERT": "yes",
        "APP_AUTH_SECRET": engines.PASSWORD * 2,
    }  # fmt: skip
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "spikes.timeseries_scale.app:app", "--port", str(PORT), "--log-level", "error"],
        env=env, stdout=subprocess.DEVNULL,
    )  # fmt: skip
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/openapi.json").read()
            return server
        except OSError:
            time.sleep(0.2)
    raise RuntimeError("The API did not start.")


def _call(path: str, query: dict | None = None, body: dict | None = None) -> tuple[float, int]:
    url = f"{BASE}{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {engines.TOKEN}"})
    if body is not None:
        request.data = json.dumps(body).encode()
        request.add_header("Content-Type", "application/json")
    began = time.perf_counter()
    with urllib.request.urlopen(request) as response:
        size = len(response.read())
    return (time.perf_counter() - began) * 1000, size


def _measure(name: str, runs: int, call: Callable[[], tuple[float, int]]) -> dict:
    samples = [call() for _ in range(runs)]
    ms = sorted(s[0] for s in samples)
    row = {
        "case": name, "runs": runs, "first_ms": round(samples[0][0], 1), "p50_ms": round(statistics.median(ms), 1),
        "p95_ms": round(ms[min(len(ms) - 1, int(0.95 * len(ms)))], 1), "max_ms": round(ms[-1], 1),
        "kb": round(statistics.median(s[1] for s in samples) / 1024, 1),
    }  # fmt: skip
    print(f"  {name:<44} p50 {row['p50_ms']:>9} ms   p95 {row['p95_ms']:>9} ms   {row['kb']:>9} kB", flush=True)
    return row


def run(platform, slow: bool = True) -> list[dict]:
    with load._admin(platform) as admin:
        ids = [r[0] for r in admin.execute("SELECT id FROM bench_channel ORDER BY n").fetchall()]
        if platform == "mssql":
            admin.execute("EXEC sp_set_session_context N'OrgId', 1")
        stored = [
            r[0]
            for r in admin.execute(
                'SELECT "Channel_ID" FROM dbo."ScalarRollupChannel"' if platform == "postgres"
                else "SELECT Channel_ID FROM dbo.ScalarRollupChannel"
            ).fetchall()
        ]  # fmt: skip
        span = admin.execute(
            f'SELECT MAX("Timestamp") FROM dbo."Observation" WHERE "Channel_ID" = {ids[0]}' if platform == "postgres"
            else f"SELECT MAX([Timestamp]) FROM dbo.Observation WHERE Channel_ID = {ids[0]}"
        ).fetchone()[0] - START  # fmt: skip
    rng = random.Random(1)

    # Copied channels hold no readings to take an extent from, so their window is given.
    everything = {"from": START.isoformat() + "Z", "to": (START + span).isoformat() + "Z"}

    def window(share: float) -> dict:
        if share == 1:
            return {}
        a = START + (span * (1 - share)) * rng.random()
        return {"from": a.isoformat() + "Z", "to": (a + span * share).isoformat() + "Z"}

    toronto = ZoneInfo("America/Toronto")
    midnights = [datetime(2025, 3, 1, tzinfo=toronto) + timedelta(days=d) for d in range(13)]
    days = {"edges": [m.isoformat() for m in midnights], "qualities": [0, 1, 2, 6]}

    server = _serve(platform)
    try:
        rows = []
        for name, share in (("whole series", 1), ("10 %", 0.1), ("1 %", 0.01), ("0.1 %", 0.001)):
            rows.append(
                _measure(
                    f"rollup   {name}",
                    40,
                    lambda share=share: _call(f"/scale/channels/{rng.choice(ids)}/overview", window(share)),
                )
            )
        rows.append(
            _measure(
                f"rollup   whole series, any of {len(stored)} channels", 200,
                lambda: _call(f"/scale/channels/{rng.choice(stored)}/overview", everything),
            )
        )  # fmt: skip
        for n in (20, 200):
            if n <= len(stored):
                rows.append(
                    _measure(
                        f"rollup   report, {n} channels x 12 local days", 10,
                        lambda n=n: _call("/scale/report", body={"channel_ids": rng.sample(stored, n), **days}),
                    )
                )  # fmt: skip
        if slow:
            for name, share in (("whole series", 1), ("10 %", 0.1), ("1 %", 0.01), ("0.1 %", 0.001)):
                rows.append(
                    _measure(
                        f"existing {name}",
                        3 if share == 1 else 10,
                        lambda share=share: _call(f"/timeseries/{rng.choice(ids)}", window(share)),
                    )
                )
    finally:
        server.terminate()
        server.wait()
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=("postgres", "mssql"))
    parser.add_argument("--skip-existing", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()
    rows = run(args.platform, not args.skip_existing)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(
                {"platform": args.platform, "sizes": load.sizes(args.platform), "rows": rows}, f, indent=1, default=int
            )


if __name__ == "__main__":
    main()
