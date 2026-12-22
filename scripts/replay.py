"""Send the recorded webhook fixtures to a running ci-radar, signed like GitHub does.

Usage: CI_RADAR_WEBHOOK_SECRET=... uv run scripts/replay.py [--url URL]
"""

import argparse
import json
import os
import sys
from pathlib import Path

import httpx2

from ci_radar.ingest.signature import sign

FIXTURES = Path(__file__).parent.parent / "fixtures" / "webhooks"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000/webhook")
    url = parser.parse_args().url
    secret = os.environ["CI_RADAR_WEBHOOK_SECRET"]
    failed = False
    for path in sorted(FIXTURES.glob("*.json")):
        fixture = json.loads(path.read_text())
        body = json.dumps(fixture["payload"]).encode()
        response = httpx2.post(
            url,
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-GitHub-Event": fixture["event"],
                "X-GitHub-Delivery": fixture["delivery"],
                "X-Hub-Signature-256": sign(secret, body),
            },
        )
        print(f"{path.name}: {response.status_code} {response.text}")
        failed |= not response.is_success
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
