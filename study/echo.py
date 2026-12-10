"""Echo Volume: how much of a Solana pool's recent volume is wallets trading against themselves.

Shared by the study scripts. Standard library only.

Data source: Coingecko onchain API (GeckoTerminal). With COINGECKO_API_KEY set it calls
api.coingecko.com (Demo key) or pro-api.coingecko.com (COINGECKO_PLAN=pro, Analyst/Pro key);
without a key it calls the keyless public onchain API at api.geckoterminal.com/api/v2, which
serves the same /onchain schema.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

KEY = os.environ.get("COINGECKO_API_KEY", "").strip()
PLAN = os.environ.get("COINGECKO_PLAN", "demo").strip().lower()

if KEY and PLAN == "pro":
    ONCHAIN = "https://pro-api.coingecko.com/api/v3/onchain"
    HEADERS = {"x-cg-pro-api-key": KEY}
    PAUSE = 0.2
elif KEY:
    ONCHAIN = "https://api.coingecko.com/api/v3/onchain"
    HEADERS = {"x-cg-demo-api-key": KEY}
    PAUSE = 2.1
else:
    ONCHAIN = "https://api.geckoterminal.com/api/v2"
    HEADERS = {}
    PAUSE = float(os.environ.get("ECHO_PAUSE", "4"))  # keyless onchain API: stay well under its per-minute limit

SIMPLE = "https://api.coingecko.com/api/v3"
UA = "echo-volume-study/1.0"
CALLS = {"n": 0}


def get(url: str, params: dict | None = None, retries: int = 4) -> dict:
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    last = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", **HEADERS})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                CALLS["n"] += 1
                time.sleep(PAUSE)
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429:
                print(f"429 on {url[-60:]}, backing off", file=sys.stderr, flush=True)
                time.sleep(15 * (attempt + 1))
                continue
            if e.code >= 500:
                time.sleep(5)
                continue
            raise
        except urllib.error.URLError as e:
            last = e
            time.sleep(5)
    raise RuntimeError(f"failed after {retries} tries: {url} ({last})")


def onchain(path: str, **params) -> dict:
    return get(ONCHAIN + path, params or None)


def f(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def pool_row(p: dict) -> dict:
    a = p["attributes"]
    rel = p.get("relationships", {})
    tx24 = a.get("transactions", {}).get("h24", {})
    return {
        "address": a["address"],
        "name": a["name"],
        "dex": rel.get("dex", {}).get("data", {}).get("id"),
        "base_token": rel.get("base_token", {}).get("data", {}).get("id", "").replace("solana_", ""),
        "quote_token": rel.get("quote_token", {}).get("data", {}).get("id", "").replace("solana_", ""),
        "created": a.get("pool_created_at"),
        "reserve_usd": f(a.get("reserve_in_usd")),
        "vol24_usd": f(a.get("volume_usd", {}).get("h24")),
        "vol1_usd": f(a.get("volume_usd", {}).get("h1")),
        "chg24": f(a.get("price_change_percentage", {}).get("h24")),
        "chg1": f(a.get("price_change_percentage", {}).get("h1")),
        "price_usd": f(a.get("base_token_price_usd")),
        "buys24": tx24.get("buys"), "sells24": tx24.get("sells"),
        "traders24": tx24.get("unique_traders") or None,
    }


def echo_metrics(trades: list[dict]) -> dict:
    """Metrics over the pool's most recent trades (the API returns up to 300).

    echo share = sum over wallets of 2*min(bought, sold) / total volume.
    atomic share = volume in transactions where the same wallet both bought and sold in this pool.
    Such a transaction carries no price risk at all; it only adds volume.
    Echo is the part of the volume that left the wallet's position where it started:
    buy-then-sell or sell-then-buy by the same signer inside the window. Wash trading,
    sandwich bots and in-and-out bots all land here; none of it is someone building
    or exiting a position.
    """
    by = {}
    legs = {}  # (tx, wallet) -> set of sides, for same-transaction round trips
    times = []
    total = 0.0
    anomalous = 0.0
    for t in trades:
        a = t["attributes"]
        v = f(a.get("volume_in_usd"))
        w = a.get("tx_from_address") or "?"
        b, s, n = by.get(w, (0.0, 0.0, 0))
        if a.get("kind") == "buy":
            b += v
        else:
            s += v
        by[w] = (b, s, n + 1)
        legs.setdefault((a.get("tx_hash"), w), []).append((a.get("kind"), v))
        total += v
        if a.get("is_anomalous"):
            anomalous += v
        times.append(a.get("block_timestamp"))
    if not trades or total <= 0:
        return {"trades": len(trades), "total_usd": 0.0}
    matched = sum(2 * min(b, s) for b, s, _ in by.values())
    vols = sorted((b + s for b, s, _ in by.values()), reverse=True)
    ts = sorted(t for t in times if t)
    span_min = None
    if len(ts) >= 2:
        from datetime import datetime
        t0 = datetime.fromisoformat(ts[0].replace("Z", "+00:00"))
        t1 = datetime.fromisoformat(ts[-1].replace("Z", "+00:00"))
        span_min = round((t1 - t0).total_seconds() / 60, 2)
    buys = sum(b for b, _, _ in by.values())
    sells = sum(s for _, s, _ in by.values())
    round_trippers = sum(1 for b, s, _ in by.values() if b > 0 and s > 0)
    atomic = sum(v for sides in legs.values() if len({k for k, _ in sides}) > 1 for _, v in sides)
    return {
        "trades": len(trades),
        "atomic_share": round(atomic / total, 4),
        "wallets": len(by),
        "round_trip_wallets": round_trippers,
        "span_min": span_min,
        "total_usd": round(total, 2),
        "echo_share": round(matched / total, 4),
        "top5_share": round(sum(vols[:5]) / total, 4),
        "net_flow_usd": round(buys - sells, 2),
        "anomalous_share": round(anomalous / total, 4),
        "first_ts": ts[0] if ts else None,
        "last_ts": ts[-1] if ts else None,
    }


def trades(pool: str) -> list[dict]:
    return onchain(f"/networks/solana/pools/{pool}/trades").get("data", [])


def pool(pool_addr: str) -> dict:
    return onchain(f"/networks/solana/pools/{pool_addr}").get("data", {})
