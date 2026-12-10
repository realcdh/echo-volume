"""Follow-up: re-read every pool of a snapshot and record what happened since.

Usage: python3 study/follow.py data/snapshot_<T>.json data/follow_<T>_<label>.json
Uses /networks/solana/pools/multi/{addresses} (30 pools a call).
"""
import json
import sys
from datetime import datetime, timezone

import echo


def main(snap_path, out):
    snap = json.load(open(snap_path))
    addrs = []
    for rows in snap["cohorts"].values():
        for r in rows:
            if r["address"] not in addrs:
                addrs.append(r["address"])
    now = {}
    for i in range(0, len(addrs), 30):
        chunk = ",".join(addrs[i:i + 30])
        for p in echo.onchain(f"/networks/solana/pools/multi/{chunk}").get("data", []):
            r = echo.pool_row(p)
            now[r["address"]] = {k: r[k] for k in ("reserve_usd", "price_usd", "vol1_usd", "vol24_usd", "chg1", "chg24")}
    t0 = datetime.fromisoformat(snap["finished_utc"])
    t1 = datetime.now(timezone.utc)
    doc = {"snapshot": snap_path.split("/")[-1], "at_utc": t1.isoformat(timespec="seconds"),
           "hours_after": round((t1 - t0).total_seconds() / 3600, 2), "pools": now, "missing": [a for a in addrs if a not in now]}
    json.dump(doc, open(out, "w"), indent=1)
    print("wrote", out, len(now), "pools", doc["hours_after"], "h", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
