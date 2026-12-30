"""
Lightweight AI status reporter for your main PC when petable is hosted on a spare computer.
Usage:
    python scripts/report_ai_status.py --server http://192.168.1.50:8000 --interval 15
"""
import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from services.ai_status_service import collect_local_ai_status  # noqa: E402


_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def push_once(server_url: str) -> None:
    payload = collect_local_ai_status()
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{server_url.rstrip('/')}/api/ai-status/report",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with _DIRECT_OPENER.open(req, timeout=10) as resp:
        resp.read()


def main() -> None:
    parser = argparse.ArgumentParser(description="Push local Antigravity CLI & Codex status to petable server")
    parser.add_argument("--server", required=True, help="petable server URL, e.g. http://192.168.1.50:8000")
    parser.add_argument("--interval", type=int, default=15, help="Push interval in seconds (default: 15)")
    args = parser.parse_args()

    print(f"[petable-reporter] Pushing AI status to {args.server} every {args.interval}s...")
    while True:
        try:
            push_once(args.server)
        except Exception as exc:
            print(f"[petable-reporter] push failed: {exc}")
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
