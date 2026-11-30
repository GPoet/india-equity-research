"""Fetch (or top up) the filing events behind the gem catalyst signals.

Usage: uv run python scripts/fetch_events.py
Writes data/gems/events.pkl.xz: insider market trades and order announcements since 2021.
"""

from __future__ import annotations

import sys
import time
from datetime import date
from pathlib import Path

from eqr.gems.catalysts import update
from eqr.pipeline import Context

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    t0 = time.time()
    events, covered = update(
        ROOT / "data" / "gems" / "events.pkl.xz", Context().client, date.today()
    )
    counts = events["kind"].value_counts().to_dict() if not events.empty else {}
    print(
        f"{len(events):,} events, {covered[0]} to {covered[1]}: {counts} ({time.time() - t0:.0f}s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
