"""Check Coingecko trade records against the Solana chain itself.

For a sample of trades from a snapshot, fetch the transaction from a Solana RPC node and check
  1. the transaction exists and succeeded,
  2. the wallet Coingecko names (tx_from_address) signed it,
  3. the pool side's balance of the traded token moved by the net amount Coingecko reports (within 1 %),
  4. every swap leg Coingecko records in that transaction shows up as an SPL token transfer of that amount
     (within 1 %) — for a buy and a sell in one transaction the net is tiny, so this is the real check there.

Usage: python3 study/verify_onchain.py data/snapshot_<T>_trades.json data/verify_<T>.json [per_pool] [pools]
RPC: SOLANA_RPC env, default https://api.mainnet-beta.solana.com
"""
import json
import os
import random
import sys
import time
import urllib.request

RPC = os.environ.get("SOLANA_RPC", "https://api.mainnet-beta.solana.com")
WSOL = "So11111111111111111111111111111111111111112"


def rpc(method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    for attempt in range(5):
        req = urllib.request.Request(RPC, data=body, headers={"Content-Type": "application/json", "User-Agent": "echo-volume-study/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                out = json.loads(r.read().decode())
            if "error" in out:
                raise RuntimeError(out["error"])
            time.sleep(0.6)
            return out.get("result")
        except Exception as e:  # rate limit or transient
            last = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"rpc failed: {last}")


def owner_deltas(tx, mint):
    """Net change of `mint` per owner across the transaction."""
    d = {}
    for side, sign in (("preTokenBalances", -1), ("postTokenBalances", 1)):
        for b in tx["meta"].get(side, []) or []:
            if b.get("mint") == mint and b.get("owner"):
                d[b["owner"]] = d.get(b["owner"], 0.0) + sign * float(b["uiTokenAmount"]["uiAmountString"] or 0)
    return d


def token_transfers(tx, mint):
    """Amounts of `mint` moved by SPL token transfer instructions, top level and inner."""
    keys = [k["pubkey"] if isinstance(k, dict) else k for k in tx["transaction"]["message"]["accountKeys"]]
    acct = {}
    for b in (tx["meta"].get("preTokenBalances") or []) + (tx["meta"].get("postTokenBalances") or []):
        acct[keys[b["accountIndex"]]] = (b["mint"], b["uiTokenAmount"]["decimals"])
    ixs = list(tx["transaction"]["message"]["instructions"])
    for inner in tx["meta"].get("innerInstructions") or []:
        ixs += inner["instructions"]
    out = []
    for ix in ixs:
        p = ix.get("parsed")
        if not isinstance(p, dict) or p.get("type") not in ("transfer", "transferChecked"):
            continue
        i = p["info"]
        if p["type"] == "transferChecked":
            if i.get("mint") == mint:
                out.append(float(i["tokenAmount"]["uiAmountString"]))
        elif "amount" in i:  # spl-token transfer (system transfers carry lamports, no "amount")
            m = acct.get(i.get("source")) or acct.get(i.get("destination"))
            if m and m[0] == mint:
                out.append(int(i["amount"]) / 10 ** m[1])
    return out


def pool_vaults(tx, wallet, mint_a, amt_a, mint_b, amt_b, usd):
    """Read the pool's own token accounts from the transaction: the owner (not the signer) holding
    both traded tokens with the largest value after the transaction. Prices come from this trade's
    own amounts (usd / amount), so no other price source is needed. Returns (owner, value_usd)."""
    if not (amt_a and amt_b and usd):
        return None, None
    price = {mint_a: usd / amt_a, mint_b: usd / amt_b}
    hold = {}
    for b in tx["meta"].get("postTokenBalances") or []:
        o, m = b.get("owner"), b.get("mint")
        if o and o != wallet and m in price:
            hold.setdefault(o, {}).setdefault(m, 0.0)
            hold[o][m] += float(b["uiTokenAmount"]["uiAmountString"] or 0)
    both = {o: sum(v * price[m] for m, v in h.items()) for o, h in hold.items() if len(h) == 2}
    if not both:
        return None, None
    o = max(both, key=both.get)
    return o, round(both[o], 2)


def token_delta(tx, owner, mint):
    return owner_deltas(tx, mint).get(owner, 0.0)


def sol_delta(tx, owner):
    keys = tx["transaction"]["message"]["accountKeys"]
    keys = [k["pubkey"] if isinstance(k, dict) else k for k in keys]
    if owner not in keys:
        return 0.0
    i = keys.index(owner)
    fee = tx["meta"]["fee"] if i == 0 else 0
    return (tx["meta"]["postBalances"][i] - tx["meta"]["preBalances"][i] + fee) / 1e9


def check(tr, legs):
    """legs: Coingecko records in the same pool with this transaction hash.

    Checks: the transaction exists and succeeded; the wallet Coingecko names signed it; and the token
    amount Coingecko reports actually moved in the transaction. A swap moves tokens between the pool's
    vault and a trader account, and bots often route the output to an account owned by another address,
    so the amount check looks for the pool-side owner whose net change is exactly the opposite of
    Coingecko's record (net, if the wallet made several swaps in this pool in one transaction); it also
    records whether a trader-side owner matches and whether that owner is the signer.
    """
    ts, sig, wallet, kind, usd, from_mint, from_amt, to_mint, to_amt, _ = tr
    tx = rpc("getTransaction", [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1}])
    if tx is None:
        return {"sig": sig, "found": False}
    keys = tx["transaction"]["message"]["accountKeys"]
    signers = [k["pubkey"] for k in keys if isinstance(k, dict) and k.get("signer")]
    res = {"sig": sig, "found": True, "ok": tx["meta"]["err"] is None, "signed_by_wallet": wallet in signers,
           "fee_payer_is_wallet": bool(signers) and signers[0] == wallet}
    mint = from_mint if from_mint and from_mint != WSOL else (to_mint if to_mint and to_mint != WSOL else None)
    if mint is None:
        return res
    mine = [l for l in legs if l[2] == wallet]
    leg_amts = [float(l[6]) if l[5] == mint else float(l[8]) for l in mine]
    want = sum((-float(l[6]) if l[5] == mint else 0.0) + (float(l[8]) if l[7] == mint else 0.0) for l in mine)
    deltas = {o: d for o, d in owner_deltas(tx, mint).items() if d != 0}
    rel = lambda d: abs(d) / abs(want) if want else float("inf")
    pool_err = min((rel(d + want) for d in deltas.values()), default=float("inf"))
    trader_side = [o for o, d in deltas.items() if rel(d - want) <= 0.01]
    moved = token_transfers(tx, mint)
    seen = [any(abs(x - a) <= 0.01 * a for x in moved) for a in leg_amts]
    res.update({"legs_in_tx": len(mine), "legs_same_pool_both_sides": len({l[3] for l in mine}) > 1,
                "want": want, "got_signer": deltas.get(wallet, 0.0),
                # the pool side is Coingecko's per-pool record itself; the trader side can differ when one
                # order is split across several pools or the output goes to another owner's account
                "pool_side_rel_err": round(pool_err, 6) if pool_err != float("inf") else None,
                "amount_match": pool_err <= 0.01, "trader_side_match": bool(trader_side),
                "tokens_at_signer": wallet in trader_side,
                "legs_seen_as_transfers": sum(seen), "all_legs_seen": all(seen)})
    owner, val = pool_vaults(tx, wallet, from_mint, float(from_amt or 0), to_mint, float(to_amt or 0), float(usd or 0))
    res.update({"pool_owner": owner, "pool_vaults_usd": val})
    return res


def main(trades_path, out, per_pool=2, pools=40, seed=7):
    raw = json.load(open(trades_path))
    by_sig = {}
    for pool_addr, pool_rows in raw.items():
        for row in pool_rows:
            by_sig.setdefault((pool_addr, row[1]), []).append(row)
    rng = random.Random(seed)
    addrs = sorted(raw)
    rng.shuffle(addrs)
    sample = []
    for a in addrs[:pools]:
        rows = raw[a]
        if rows:
            for tr in rng.sample(rows, min(per_pool, len(rows))):
                sample.append((a, tr))
    results = []
    for a, tr in sample:
        try:
            r = check(tr, by_sig[(a, tr[1])])
        except Exception as e:
            r = {"sig": tr[1], "error": str(e)[:160]}
        r["pool"] = a
        results.append(r)
        print(len(results), r.get("found"), r.get("signed_by_wallet"), r.get("amount_match"), r.get("tokens_at_signer"), file=sys.stderr)
    found = [r for r in results if r.get("found")]
    amt = [r for r in found if "amount_match" in r]
    summary = {
        "sampled": len(results), "rpc_errors": sum(1 for r in results if "error" in r),
        "found": len(found), "succeeded": sum(1 for r in found if r["ok"]),
        "signed_by_wallet": sum(1 for r in found if r["signed_by_wallet"]),
        "fee_payer_is_wallet": sum(1 for r in found if r["fee_payer_is_wallet"]),
        "amount_checked": len(amt), "amount_match": sum(1 for r in amt if r["amount_match"]),
        "single_leg_checked": sum(1 for r in amt if r["legs_in_tx"] == 1),
        "single_leg_match": sum(1 for r in amt if r["legs_in_tx"] == 1 and r["amount_match"]),
        "multi_leg_checked": sum(1 for r in amt if r["legs_in_tx"] > 1),
        "multi_leg_match": sum(1 for r in amt if r["legs_in_tx"] > 1 and r["amount_match"]),
        "multi_leg_all_legs_seen": sum(1 for r in amt if r["legs_in_tx"] > 1 and r["all_legs_seen"]),
        "single_leg_seen": sum(1 for r in amt if r["legs_in_tx"] == 1 and r["all_legs_seen"]),
        "max_pool_side_rel_err": max((r["pool_side_rel_err"] for r in amt if r["amount_match"]), default=None),
        "buy_and_sell_in_one_tx": sum(1 for r in amt if r["legs_same_pool_both_sides"]),
        "tokens_at_signer": sum(1 for r in amt if r["tokens_at_signer"]),
        "trader_side_match": sum(1 for r in amt if r["trader_side_match"]),
        "rpc": RPC, "seed": seed,
    }
    json.dump({"summary": summary, "results": results}, open(out, "w"), indent=1)
    print(json.dumps(summary), file=sys.stderr)


if __name__ == "__main__":
    a = sys.argv
    main(a[1], a[2], int(a[3]) if len(a) > 3 else 2, int(a[4]) if len(a) > 4 else 40)
