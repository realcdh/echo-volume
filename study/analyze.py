"""Turn a snapshot (+ optional chain check and follow-ups) into docs/data/study.json and data/report.json.

Usage: python3 study/analyze.py data/snapshot_<T>.json [--verify data/verify_<T>.json] [--follow data/follow_*.json ...]

Cohorts in the report:
  established  the 8 blue-chip token pools + the volume leaders whose two tokens are both major assets
  leaders      the other top-40 pools by 24h volume
  trending     Coingecko's trending pools, pages 1-5
"""
import argparse
import json
import math
import re
import statistics as st
from datetime import datetime

MAJOR = {"SOL", "WSOL", "USDC", "USDT", "CBBTC", "WBTC", "WETH", "JITOSOL", "MSOL", "BSOL"}
MOSTLY_ECHO = 0.9  # reported volume at least 10x the position-moving volume
MIN_PACE = 0.1  # re-rank only pools whose 300-trade window ran at >= 10% of their 24h-average pace


def q(vals, p):
    v = sorted(vals)
    if not v:
        return None
    k = (len(v) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def rank(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(a, b):
    if len(a) < 5:
        return None
    ra, rb = rank(a), rank(b)
    ma, mb = st.mean(ra), st.mean(rb)
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    den = math.sqrt(sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb))
    return round(num / den, 3) if den else None


def auc(scores, labels):
    pos = [s for s, l in zip(scores, labels) if l]
    neg = [s for s, l in zip(scores, labels) if not l]
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return round(wins / (len(pos) * len(neg)), 3)


def age_h(created, at):
    try:
        return (at - datetime.fromisoformat(created.replace("Z", "+00:00"))).total_seconds() / 3600
    except Exception:
        return None


def is_major_pair(name):
    parts = [re.sub(r"\s+[\d.]+%$", "", p.strip()).upper() for p in name.split("/")]
    return len(parts) == 2 and all(p in MAJOR for p in parts)


def usd(x):
    return f"${x/1e6:.1f}M" if x >= 1e6 else f"${x/1e3:.0f}K"


def mult(e):
    return 1 / (1 - e) if e < 1 else float("inf")


def atomic_share(rows):
    """Share of volume in transactions where one wallet both bought and sold in the pool."""
    by, tot = {}, 0.0
    for r in rows:
        by.setdefault((r[1], r[2]), []).append(r)
        tot += r[4]
    a = sum(x[4] for v in by.values() if len({y[3] for y in v}) > 1 for x in v)
    return a / tot if tot else None


def summarize(rows):
    vals = [r["echo_share"] for r in rows]
    if not vals:
        return {"n": 0}
    return {"n": len(vals), "values": [round(v, 4) for v in vals], "median": round(st.median(vals), 4),
            "p25": round(q(vals, .25), 4), "p75": round(q(vals, .75), 4), "max": round(max(vals), 4),
            "median_wallets": st.median([r["wallets"] for r in rows]),
            "median_span_min": round(st.median([r["span_min"] for r in rows if r.get("span_min") is not None]), 2),
            "zero_liquidity": sum(1 for r in rows if r["reserve_usd"] < 1),
            "zero_liquidity_vol24": round(sum(r["vol24_usd"] for r in rows if r["reserve_usd"] < 1)),
            "vol24": round(sum(r["vol24_usd"] for r in rows)),
            "mostly_echo": sum(1 for v in vals if v >= MOSTLY_ECHO),
            "median_atomic": round(st.median([r["atomic_share"] for r in rows]), 4) if all("atomic_share" in r for r in rows) else None,
            "atomic_majority": sum(1 for r in rows if r.get("atomic_share", 0) >= 0.5)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshot")
    ap.add_argument("--verify")
    ap.add_argument("--follow", nargs="*", default=[])
    ap.add_argument("--out", default="docs/data/study.json")
    ap.add_argument("--report", default="data/report.json")
    a = ap.parse_args()
    snap = json.load(open(a.snapshot))
    t0 = datetime.fromisoformat(snap["finished_utc"])
    C = snap["cohorts"]
    ok = lambda r: r.get("trades", 0) >= 30 and r.get("echo_share") is not None

    raw = {}
    try:
        raw = json.load(open(a.snapshot.replace(".json", "_trades.json")))
    except Exception:
        pass
    for rows in C.values():
        for r in rows:
            if r["address"] in raw and "atomic_share" not in r:
                r["atomic_share"] = round(atomic_share(raw[r["address"]]) or 0.0, 4)

    leaders_all = [r for r in C["leaders"] if ok(r)]
    est = [r for r in C["bluechip"] if ok(r)] + [r for r in leaders_all if is_major_pair(r["name"])]
    seen, established = set(), []
    for r in est:
        if r["address"] not in seen:
            seen.add(r["address"]); established.append(r)
    leaders = [r for r in leaders_all if not is_major_pair(r["name"])]
    trending = [r for r in C["trending"] if ok(r)]
    groups = {"established": established, "leaders": leaders, "trending": trending}
    cohorts = {n: summarize(rows) for n, rows in groups.items()}
    elevated = math.ceil(cohorts["established"]["p75"] * 20) / 20  # upper quartile of established pools
    th = {"elevated": elevated, "mostly_echo": MOSTLY_ECHO}
    for n, c in cohorts.items():
        c["share_mostly_echo"] = round(c["mostly_echo"] / c["n"], 4)
        c["share_above_elevated"] = round(sum(1 for v in c["values"] if v >= elevated) / c["n"], 4)

    # independent check inside Coingecko's own data: 24h trades per unique trader (pool stats endpoint)
    # (deduplicated; pools whose unique-trader count sits at the apparent ~2,000 cap are left out)
    seen_i, indep = set(), []
    for r in trending + leaders_all:
        if r.get("traders24") and r["address"] not in seen_i:
            seen_i.add(r["address"]); indep.append(r)
    capped = sum(1 for r in indep if 1950 <= r["traders24"] <= 2050)
    indep = [r for r in indep if not 1950 <= r["traders24"] <= 2050]
    tpt_of = lambda r: (r["buys24"] + r["sells24"]) / r["traders24"]
    rho = lambda rows: spearman([r["echo_share"] for r in rows], [tpt_of(r) for r in rows]) if len(rows) > 5 else None
    in_t = [r for r in indep if r["address"] in {x["address"] for x in trending}]
    in_l = [r for r in indep if r["address"] in {x["address"] for x in leaders}]

    # re-rank the 24h volume leaders by volume that moved positions (window echo applied to 24h volume)
    # The window is the last 300 trades; if it ran far below the pool's 24h-average pace, most of the
    # 24h volume happened outside it and applying its echo share is a guess, so such pools are not re-ranked.
    for r in leaders_all:
        r["window_pace"] = round(r["total_usd"] / (r["vol24_usd"] * r["span_min"] / 1440), 3) if r.get("span_min") and r["vol24_usd"] > 0 else None
        r["moved_vol24_est"] = r["vol24_usd"] * (1 - r["echo_share"])
    rerank = [r for r in leaders_all if (r["window_pace"] or 0) >= MIN_PACE]
    byreal = sorted(rerank, key=lambda r: -r["moved_vol24_est"])
    rank_real = {r["address"]: i + 1 for i, r in enumerate(byreal)}
    table = [{"rank": r["rank"], "name": r["name"], "address": r["address"], "dex": r["dex"],
              "reserve_usd": r["reserve_usd"], "vol24_usd": r["vol24_usd"], "echo_share": r["echo_share"], "atomic_share": r.get("atomic_share"),
              "wallets": r["wallets"], "traders24": r["traders24"], "trades24": (r["buys24"] or 0) + (r["sells24"] or 0),
              "moved_vol24_est": round(r["moved_vol24_est"]), "window_pace": r["window_pace"], "rank_moved": rank_real.get(r["address"])}
             for r in sorted(leaders_all, key=lambda r: r["rank"])[:20]]
    top10 = sorted(leaders_all, key=lambda r: r["rank"])[:10]
    top10 = [r for r in top10 if r["address"] in rank_real]
    stay = sum(1 for r in top10 if rank_real[r["address"]] <= 10)
    pace_l = [r["window_pace"] for r in leaders if r.get("window_pace") is not None]

    def echo_k(rows, k):
        by, tot = {}, 0.0
        for ts, sig, w, kind, v, *_ in rows[:k]:
            b, s_ = by.get(w, (0.0, 0.0))
            by[w] = (b + v, s_) if kind == "buy" else (b, s_ + v)
            tot += v
        return sum(2 * min(b, s_) for b, s_ in by.values()) / tot if tot else None

    robust = {}
    for k in (50, 100, 300):
        robust[k] = {}
        for n, rows in groups.items():
            vals = [echo_k(raw[r["address"]], k) for r in rows if r["address"] in raw]
            vals = [v for v in vals if v is not None]
            robust[k][n] = round(st.median(vals), 4) if vals else None

    # pools whose stated liquidity is not credible: huge reserve, a handful of traders
    odd = [r for r in C["bluechip"] + C["leaders"] + C["trending"]
           if r["reserve_usd"] > 1e8 and (r["traders24"] or 0) < 50]
    report = {"snapshot": a.snapshot.split("/")[-1], "snapshot_utc": snap["finished_utc"], "source": snap["source"],
              "calls": snap["calls"], "thresholds": th, "cohorts": cohorts,
              "established_pools": [r["name"] + " · " + r["dex"] for r in established],
              "independent_check": {"n": len(indep), "spearman_echo_vs_trades_per_trader24": rho(indep),
                                    "within_trending": {"n": len(in_t), "spearman": rho(in_t)},
                                    "within_leaders": {"n": len(in_l), "spearman": rho(in_l)},
                                    "left_out_traders24_in_1950_2050": capped},
              "window_pace_leaders": {"median": round(st.median(pace_l), 3), "below_min": sum(1 for x in pace_l if x < MIN_PACE), "min_pace": MIN_PACE},
              "leaders_top10_reranked": len(top10),
              "leaders_top10_that_stay_top10_by_moved_volume": stay,
              "median_echo_by_window_trades": robust,
              "large_reserve_few_traders": [{"name": r["name"], "dex": r["dex"], "reserve_usd": r["reserve_usd"],
                                             "traders24": r["traders24"], "echo_share": r.get("echo_share")} for r in odd],
              "coingecko_simple_sol_usd": snap.get("coingecko_simple_sol_usd")}
    if a.verify:
        vj = json.load(open(a.verify))
        report["verification"] = vj["summary"]
        # liquidity read from the pool's own token accounts on chain vs Coingecko's reserve_in_usd
        allp = {}
        for rows in C.values():
            for r in rows:
                allp.setdefault(r["address"], r)
        chain = {}
        for x in vj["results"]:
            if x.get("pool_vaults_usd") and x["pool"] in allp:
                chain.setdefault(x["pool"], []).append(x["pool_vaults_usd"])
        cmp_ = [(allp[k], st.median(v)) for k, v in chain.items()]
        listed = [(r, c) for r, c in cmp_ if r["reserve_usd"] >= 1000]
        unlisted = [(r, c) for r, c in cmp_ if r["reserve_usd"] < 1000]
        report["liquidity_on_chain"] = {
            "pools": len(cmp_), "with_coingecko_liquidity": len(listed),
            "within_5pct": sum(1 for r, c in listed if abs(c / r["reserve_usd"] - 1) <= 0.05),
            "coingecko_under_1k": [{"name": r["name"], "address": r["address"], "coingecko_usd": r["reserve_usd"],
                                    "chain_usd": round(c), "vol24_usd": round(r["vol24_usd"])} for r, c in unlisted],
            "outliers": [{"name": r["name"], "dex": r["dex"], "ratio": round(c / r["reserve_usd"], 2)} for r, c in listed
                         if abs(c / r["reserve_usd"] - 1) > 0.05]}

    outcomes = []
    base = {r["address"]: r for r in trending + leaders if r["reserve_usd"] >= 1 and r["price_usd"] > 0}
    for fp in sorted(a.follow):
        fol = json.load(open(fp))
        xs = {"echo_share": [], "turnover_vol24_over_liquidity": [], "top5_share": [], "younger_pool": [], "chg24": []}
        ys, collapse = [], []
        for addr, r in base.items():
            now = fol["pools"].get(addr)
            if not now or now["price_usd"] <= 0:
                continue
            pr = now["price_usd"] / r["price_usd"]
            rr = now["reserve_usd"] / r["reserve_usd"]
            ys.append(math.log(pr))
            collapse.append(pr <= 0.5 or rr <= 0.5)
            xs["echo_share"].append(r["echo_share"])
            xs["turnover_vol24_over_liquidity"].append(r["vol24_usd"] / r["reserve_usd"])
            xs["top5_share"].append(r["top5_share"])
            xs["younger_pool"].append(-(age_h(r["created"], t0) or 0))
            xs["chg24"].append(r["chg24"])
        outcomes.append({"file": fp.split("/")[-1], "hours_after": fol["hours_after"], "n": len(ys), "collapsed": sum(collapse),
                         "auc_collapse": {k: auc(v, collapse) for k, v in xs.items()},
                         "spearman_vs_log_price": {k: spearman(v, ys) for k, v in xs.items()}})
    report["outcomes"] = outcomes
    json.dump(report, open(a.report, "w"), indent=1)

    E, L, T = cohorts["established"], cohorts["leaders"], cohorts["trending"]
    findings = [
        f"<b>{L['atomic_majority']}</b> of those {L['n']} leaders got most of their recent volume from one signer selling into the pool and buying back <b>inside the same transaction</b> (median {L['median_atomic']*100:.0f}% of volume). Nothing else can trade between the two legs, so the signer ends where it started, less fees. Established pools: {E['median_atomic']*100:.0f}%. Trending pools: median {T['median_atomic']*100:.0f}%, {T['atomic_majority']} of {T['n']} pools above half.",
        f"Of the {L['n']} pools among Solana's top 40 by 24h volume that are not major-asset pairs, <b>{L['mostly_echo']}</b> had 90% or more of their recent volume come straight back (reported volume at least 10× what moved positions). For <b>{L['zero_liquidity']}</b> of the 32 Coingecko reported $0 or no liquidity at snapshot time after reporting {usd(L['zero_liquidity_vol24'])} of 24h volume between them.",
        f"Coingecko's trending list is much cleaner: median echo <b>{T['median']*100:.0f}%</b>, and {T['mostly_echo']} of {T['n']} pools at 90% or more.",
        f"Even established pools are not all position-taking: median echo <b>{E['median']*100:.0f}%</b> on {E['n']} pools such as SOL/USDC, mostly arbitrage and market-making bots trading both ways. That is the normal range, so the page calls a pool inflated only above <b>{elevated*100:.0f}%</b> (their upper quartile).",
        f"Of the 10 biggest pools by reported 24h volume, {len(top10)} have a trade window long enough to re-rank (the other {10 - len(top10)} ran at under {MIN_PACE*100:.0f}% of their 24h-average pace). Ranked by volume that moved positions, only <b>{stay}</b> of those {len(top10)} stay in the top 10.",
        f"Cross-check against a figure Coingecko aggregates separately, 24h trades per unique trader: Spearman <b>{report['independent_check']['spearman_echo_vs_trades_per_trader24']}</b> over {len(indep)} pools, {report['independent_check']['within_trending']['spearman']} within trending alone (pools at the apparent 2,000-trader cap left out).",
    ]
    if a.verify:
        v = report["verification"]
        findings.append(f"Chain check on {v['found']} sampled trades, read back from a Solana RPC node: all {v['succeeded']} transactions exist and succeeded and <b>{v['signed_by_wallet']}/{v['found']}</b> were signed by the wallet Coingecko names. In <b>{v['single_leg_match']}/{v['single_leg_checked']}</b> single swaps the pool's token balance moved by the amount Coingecko reports (largest gap {v['max_pool_side_rel_err']*100:.2f}%). {v['buy_and_sell_in_one_tx']} sampled transactions held a sell and a buy by the same signer; in <b>{v['multi_leg_all_legs_seen']}/{v['multi_leg_checked']}</b> both legs show up as token transfers of the reported amounts; their tiny net differs from the pool's, which keeps the swap fees.")
    lq = report.get("liquidity_on_chain")
    if lq and lq["coingecko_under_1k"]:
        u = lq["coingecko_under_1k"]
        lo, hi_ = min(x["chain_usd"] for x in u), max(x["chain_usd"] for x in u)
        findings.append(f"Liquidity read from the pools' own token accounts on chain matches Coingecko within 5% for <b>{lq['within_5pct']}/{lq['with_coingecko_liquidity']}</b> sampled pools. The {len(u)} sampled pools Coingecko listed at $0 (or under $1K) are not empty: on chain each held <b>{usd(lo)}–{usd(hi_)}</b>, against {usd(min(x['vol24_usd'] for x in u))}–{usd(max(x['vol24_usd'] for x in u))} of reported 24h volume, so the reported volume equals {min(x['vol24_usd'] / x['chain_usd'] for x in u):.0f} to {max(x['vol24_usd'] / x['chain_usd'] for x in u):.0f} times what the pool holds, every day.")
    if odd:
        o = odd[0]
        findings.append(f"Stated liquidity can mislead too: {o['name']} on {o['dex']} reported <b>{usd(o['reserve_usd'])}</b> of liquidity with <b>{o['traders24']}</b> traders in 24h.")
    if outcomes:
        o = outcomes[-1]
        sp = o["spearman_vs_log_price"]["echo_share"]
        if o["collapsed"] >= 5:
            findings.append(f"{o['hours_after']:.0f} h later, {o['collapsed']} of {o['n']} pools had halved in price or liquidity. Echo share separated them with AUC <b>{o['auc_collapse']['echo_share']}</b>; volume÷liquidity <b>{o['auc_collapse']['turnover_vol24_over_liquidity']}</b>; pool age <b>{o['auc_collapse']['younger_pool']}</b>.")
        else:
            findings.append(f"What happened next: {o['hours_after']:.0f} h later only {o['collapsed']} of {o['n']} pools had halved in price or liquidity, too few to test a warning. Echo share and the price change over that hour: Spearman {sp}, close to nothing. Echo Volume reads what volume is made of; it does not forecast price.")
    hi = sorted([r for r in leaders if r["reserve_usd"] > 1000], key=lambda r: -r["echo_share"])
    tr_mid = sorted([r for r in trending if r["reserve_usd"] > 1000], key=lambda r: r["echo_share"])
    sol = next((r for r in established if r["name"].startswith("SOL / USDC")), established[0])
    examples = []
    if hi:
        examples.append({"label": f"{hi[0]['name']} (volume leader)", "address": hi[0]["address"]})
    if tr_mid:
        m = tr_mid[len(tr_mid) // 2]
        examples.append({"label": f"{m['name']} (trending)", "address": m["address"]})
    examples.append({"label": f"{sol['name']} ({sol['dex']})", "address": sol["address"]})
    site = {"snapshot_utc": snap["finished_utc"],
            "subtitle": f"{T['n']} trending pools, Solana's top 40 pools by 24h volume and {E['n']} established pools, "
                        f"{snap['finished_utc'][:16].replace('T', ' ')} UTC. Each pool: its last 300 trades from the Coingecko onchain API.",
            "thresholds": th,
            "cohorts": {n: {k: c[k] for k in ("n", "values", "median", "p25", "p75", "mostly_echo", "share_mostly_echo", "share_above_elevated", "zero_liquidity", "median_atomic", "atomic_majority")} for n, c in cohorts.items()},
            "findings": findings, "leaders_table": table, "examples": examples}
    json.dump(site, open(a.out, "w"), indent=1)
    print(json.dumps({k: report.get(k) for k in ("thresholds", "independent_check", "leaders_top10_that_stay_top10_by_moved_volume",
                                                  "median_echo_by_window_trades", "large_reserve_few_traders", "verification")}, indent=1))
    for n, c in cohorts.items():
        print(n, {k: c[k] for k in ("n", "median_atomic", "atomic_majority", "median", "p25", "p75", "max", "mostly_echo", "share_above_elevated", "median_wallets", "median_span_min", "zero_liquidity")})
    print("established:", report["established_pools"])
    for o in outcomes:
        print(json.dumps(o))


if __name__ == "__main__":
    main()
