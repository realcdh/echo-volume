"""Snapshot: echo metrics for three cohorts of Solana pools, all from the Coingecko onchain API.

  trending  - pages 1-5 of /networks/solana/trending_pools (what a trader is shown first)
  leaders   - pages 1-2 of /networks/solana/pools sorted by 24h volume
  bluechip  - the most-traded pool (24h unique traders) of eight established Solana tokens (baseline)

Usage: python3 study/snapshot.py data/snapshot_<UTC>.json
"""
import json
import sys
import time
from datetime import datetime, timezone

import echo

BLUECHIP_MINTS = {
    "SOL": "So11111111111111111111111111111111111111112",
    "JUP": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
    "BONK": "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
    "WIF": "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm",
    "RAY": "4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R",
    "JTO": "jtojtomepa8beP8AuQc6eXt5FriJwfFMwQx2v2f9mCL",
    "PYTH": "HZ1JovNiVvGrGNiiYvEozEVgZ58xaU3RKwX8eACQBCt3",
    "ORCA": "orcaEKTdK7LKz57vaAYr9QeNsVEPfiu6QeMU1kektZE",
}


def main(out, only=None, merge=None):
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cohorts = {"trending": [], "leaders": [], "bluechip": []}
    seen = set()
    for page in (range(1, 6) if not only or "trending" in only else []):
        for p in echo.onchain("/networks/solana/trending_pools", page=page).get("data", []):
            r = echo.pool_row(p)
            if r["address"] not in seen:
                seen.add(r["address"]); r["rank"] = len(cohorts["trending"]) + 1
                cohorts["trending"].append(r)
    for page in (range(1, 3) if not only or "leaders" in only else []):
        for p in echo.onchain("/networks/solana/pools", page=page, sort="h24_volume_usd_desc").get("data", []):
            r = echo.pool_row(p)
            r["rank"] = len(cohorts["leaders"]) + 1
            cohorts["leaders"].append(r)
    for sym, mint in (BLUECHIP_MINTS.items() if not only or "bluechip" in only else []):
        pools = echo.onchain(f"/networks/solana/tokens/{mint}/pools", page=1).get("data", [])
        # the pool most people trade, not the one with the largest stated reserve: on 10 Dec 2026 the
        # largest-reserve SOL pool claimed $1.9B of liquidity with 7 traders in 24h
        rows = sorted((echo.pool_row(p) for p in pools), key=lambda r: -(r["traders24"] or 0))
        if rows:
            rows[0]["symbol"] = sym
            cohorts["bluechip"].append(rows[0])
    sol = echo.get(echo.SIMPLE + "/simple/price", {"ids": "solana", "vs_currencies": "usd"})
    cache = {}
    raw = {}
    for name, rows in cohorts.items():
        for r in rows:
            a = r["address"]
            if a not in cache:
                try:
                    tr = echo.trades(a)
                except Exception as e:  # keep going, record the failure
                    r["error"] = str(e)[:200]
                    continue
                cache[a] = echo.echo_metrics(tr)
                print(f"{name} {len(cache)} {r['name'][:24]} echo={cache[a].get('echo_share')} calls={echo.CALLS['n']}", file=sys.stderr, flush=True)
                raw[a] = [[t["attributes"]["block_timestamp"], t["attributes"]["tx_hash"],
                           t["attributes"]["tx_from_address"], t["attributes"]["kind"],
                           round(echo.f(t["attributes"]["volume_in_usd"]), 4),
                           t["attributes"].get("from_token_address"), t["attributes"].get("from_token_amount"),
                           t["attributes"].get("to_token_address"), t["attributes"].get("to_token_amount"),
                           t["attributes"].get("price_to_in_usd") if t["attributes"]["kind"] == "sell" else t["attributes"].get("price_from_in_usd")]
                          for t in tr]
            r.update(cache[a])
        print(name, len(rows), "pools", echo.CALLS["n"], "calls", file=sys.stderr)
    doc = {"started_utc": started, "finished_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "source": echo.ONCHAIN, "calls": echo.CALLS["n"], "coingecko_simple_sol_usd": sol.get("solana", {}).get("usd"),
           "cohorts": cohorts}
    if merge:  # replace the named cohorts inside an existing snapshot, keep the rest
        base = json.load(open(merge))
        rawb = json.load(open(merge.replace(".json", "_trades.json")))
        for n in only:
            base["cohorts"][n] = cohorts[n]
            base.setdefault("cohort_times", {})[n] = [started, doc["finished_utc"]]
        rawb.update(raw)
        base["calls"] += echo.CALLS["n"]
        doc, raw = base, rawb
    json.dump(doc, open(out, "w"), indent=1)
    json.dump(raw, open(out.replace(".json", "_trades.json"), "w"))
    print("wrote", out, echo.CALLS["n"], "calls", file=sys.stderr)


if __name__ == "__main__":
    # python3 study/snapshot.py OUT.json [--only bluechip,leaders --merge-into EXISTING.json]
    args = sys.argv[1:]
    only = args[args.index("--only") + 1].split(",") if "--only" in args else None
    merge = args[args.index("--merge-into") + 1] if "--merge-into" in args else None
    main(args[0], only, merge)
