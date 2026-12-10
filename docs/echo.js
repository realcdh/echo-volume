// Echo Volume — browser side. Same math as study/echo.py.
// Data: Coingecko onchain API. Keyless by default (api.geckoterminal.com/api/v2, the public
// onchain API); with a Demo key saved in this browser it calls api.coingecko.com/api/v3/onchain.
// Chain checks: Solana JSON-RPC getTransaction.

const WSOL = "So11111111111111111111111111111111111111112";
// api.mainnet-beta.solana.com refuses browser requests (403 with any Origin), so the page uses a public node that allows them.
const RPC_DEFAULT = "https://solana-rpc.publicnode.com";

export function apiBase() {
  const key = localStorage.getItem("cg_demo_key") || "";
  return key
    ? { base: "https://api.coingecko.com/api/v3/onchain", headers: { "x-cg-demo-api-key": key }, label: "Coingecko API (Demo key)" }
    : { base: "https://api.geckoterminal.com/api/v2", headers: {}, label: "Coingecko onchain API (keyless)" };
}

const cache = new Map();
export async function cg(path) {
  const { base, headers } = apiBase();
  const url = base + path;
  const hit = cache.get(url);
  if (hit && Date.now() - hit.t < 60_000) return hit.v;
  // The keyless API answers a rate-limited request without CORS headers, so the browser sees a network
  // error rather than a 429. Retry twice with a pause, then say so plainly.
  let r = null;
  for (let i = 0; i < 3 && !r; i++) {
    try { r = await fetch(url, { headers: { accept: "application/json", ...headers } }); }
    catch (e) { await new Promise((ok) => setTimeout(ok, 4000 * (i + 1))); }
    if (r && r.status === 429) { r = null; await new Promise((ok) => setTimeout(ok, 4000 * (i + 1))); }
  }
  if (!r) throw new Error("The keyless Coingecko onchain API is rate-limiting this connection (about 30 calls a minute). Wait a minute and try again, or add a Demo key.");
  if (!r.ok) throw new Error(`API ${r.status} for ${path}`);
  const v = await r.json();
  cache.set(url, { t: Date.now(), v });
  return v;
}

const num = (x) => { const n = parseFloat(x); return Number.isFinite(n) ? n : 0; };

// Accepts a pool address or a token mint. A mint resolves to the pool with the most traders in 24h
// (not the largest stated reserve: on 10 Dec 2026 the largest-reserve SOL pool claimed $1.9B with 7 traders).
export async function resolvePool(addr) {
  addr = addr.trim();
  if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(addr)) throw new Error("That is not a Solana address (base58, 32 to 44 characters).");
  try {
    const p = await cg(`/networks/solana/pools/${encodeURIComponent(addr)}`);
    if (p && p.data) return { pool: p.data, via: "pool" };
  } catch (e) { /* not a pool, try as a token */ }
  const t = await cg(`/networks/solana/tokens/${encodeURIComponent(addr)}/pools?page=1`);
  const traders = (p) => num(p.attributes.transactions?.h24?.unique_traders);
  const pools = (t.data || []).sort((a, b) => traders(b) - traders(a));
  if (!pools.length) throw new Error("No Solana pool found for that address.");
  return { pool: pools[0], via: "token", others: pools.length - 1 };
}

export async function trades(poolAddr) {
  const t = await cg(`/networks/solana/pools/${poolAddr}/trades`);
  return t.data || [];
}

export function echoMetrics(list) {
  const by = new Map();
  const legs = new Map(); // tx|wallet -> sides, for same-transaction round trips
  let total = 0, buys = 0, sells = 0;
  const times = [];
  for (const t of list) {
    const a = t.attributes;
    const v = num(a.volume_in_usd);
    const w = a.tx_from_address || "?";
    const o = by.get(w) || { wallet: w, bought: 0, sold: 0, n: 0 };
    if (a.kind === "buy") { o.bought += v; buys += v; } else { o.sold += v; sells += v; }
    o.n += 1;
    by.set(w, o);
    const key = a.tx_hash + "|" + w;
    const l = legs.get(key) || { kinds: new Set(), vol: 0 };
    l.kinds.add(a.kind); l.vol += v; legs.set(key, l);
    total += v;
    times.push(Date.parse(a.block_timestamp));
  }
  const wallets = [...by.values()].map((o) => ({ ...o, matched: 2 * Math.min(o.bought, o.sold), vol: o.bought + o.sold }))
    .sort((a, b) => b.vol - a.vol);
  const matched = wallets.reduce((s, o) => s + o.matched, 0);
  const top5 = wallets.slice(0, 5).reduce((s, o) => s + o.vol, 0);
  const span = times.length > 1 ? (Math.max(...times) - Math.min(...times)) / 60000 : 0;
  const atomic = [...legs.values()].filter((l) => l.kinds.size > 1).reduce((s, l) => s + l.vol, 0);
  const atomicTx = new Set([...legs.entries()].filter(([, l]) => l.kinds.size > 1).map(([k]) => k.split("|")[0]));
  return {
    trades: list.length, wallets, total, buys, sells,
    atomicShare: total ? atomic / total : 0, atomicTx,
    echoShare: total ? matched / total : 0,
    top5Share: total ? top5 / total : 0,
    roundTrippers: wallets.filter((o) => o.bought > 0 && o.sold > 0).length,
    spanMin: span, netFlow: buys - sells,
  };
}

// Plain-language verdict. Thresholds come from the study (docs/data/study.json):
// "elevated" is the upper quartile of established pools (SOL/USDC and the like), "mostly_echo" means
// reported volume is at least 10x the volume that moved positions.
export function verdict(m, th, reserveUsd) {
  const x = m.echoShare < 1 ? 1 / (1 - m.echoShare) : Infinity;
  const xs = x === Infinity ? "all" : x >= 100 ? "over 100×" : `${x.toFixed(x < 10 ? 1 : 0)}×`;
  if (m.trades < 30) return { level: "thin", text: "Too few recent trades to judge." };
  const liq = reserveUsd < 1 ? " Coingecko lists no liquidity for this pool; the Solana check below reads the pool's own token accounts." : "";
  if (m.atomicShare >= 0.5) return { level: "high", text: `${pct(m.atomicShare)} of recent volume was sold and bought back by the same signer inside a single transaction: nothing else can trade between the two legs, so the signer ends where it started, less fees. Reported volume here is ${xs} what moved positions.${liq}` };
  if (m.echoShare >= th.mostly_echo) return { level: "high", text: `${pct(m.echoShare)} of recent volume came straight back to the wallet that made it. Reported volume here is ${xs} the volume that moved positions.${liq}` };
  if (m.echoShare >= th.elevated) return { level: "mid", text: `${pct(m.echoShare)} echo, above the range of established Solana pools. Reported volume is about ${xs} what moved positions.${liq}` };
  return { level: "low", text: `${pct(m.echoShare)} echo, inside the range of established Solana pools (bots trading both ways are normal there).${liq}` };
}

export const pct = (x, d = 0) => `${(x * 100).toFixed(d)}%`;
export const usd = (x) => {
  const a = Math.abs(x);
  const s = a >= 1e9 ? (a / 1e9).toFixed(2) + "B" : a >= 1e6 ? (a / 1e6).toFixed(2) + "M" : a >= 1e3 ? (a / 1e3).toFixed(1) + "K" : a.toFixed(0);
  return (x < 0 ? "-$" : "$") + s;
};

// Check one Coingecko trade against the chain: signer and token balance change.
export async function verifyOnChain(trade, all = [trade], rpc = RPC_DEFAULT) {
  const a = trade.attributes;
  const r = await fetch(rpc, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "getTransaction", params: [a.tx_hash, { encoding: "jsonParsed", maxSupportedTransactionVersion: 1 }] }),
  });
  const j = await r.json();
  if (j.error) throw new Error(j.error.message || "RPC error");
  const tx = j.result;
  if (!tx) return { found: false };
  const keys = tx.transaction.message.accountKeys;
  const signers = keys.filter((k) => k.signer).map((k) => k.pubkey);
  const wallet = a.tx_from_address;
  // one transaction can hold several swaps by the same wallet (a buy and a sell, or a route):
  // compare the wallet's net change with the sum of all of Coingecko's records for that transaction
  const mint = a.from_token_address && a.from_token_address !== WSOL ? a.from_token_address
    : a.to_token_address && a.to_token_address !== WSOL ? a.to_token_address : null;
  const mine = all.filter((t) => t.attributes.tx_hash === a.tx_hash && t.attributes.tx_from_address === wallet);
  let want = 0;
  for (const t of mine) {
    const b = t.attributes;
    if (b.from_token_address === mint) want -= num(b.from_token_amount);
    if (b.to_token_address === mint) want += num(b.to_token_amount);
  }
  // net change of this token per owner; a swap moves it between the pool's vault and a trader account
  const deltas = new Map();
  for (const [arr, sign] of [[tx.meta.preTokenBalances, -1], [tx.meta.postTokenBalances, 1]]) {
    for (const b of arr || []) if (b.mint === mint && b.owner) deltas.set(b.owner, (deltas.get(b.owner) || 0) + sign * num(b.uiTokenAmount.uiAmountString));
  }
  const rel = (d) => (want ? Math.abs(d) / Math.abs(want) : Infinity);
  const nonzero = [...deltas].filter(([, d]) => d !== 0);
  const traderSide = nonzero.filter(([, d]) => rel(d - want) <= 0.01).map(([o]) => o);
  const poolSide = nonzero.filter(([, d]) => rel(d + want) <= 0.01).map(([o]) => o);
  // every leg should also appear as an SPL token transfer of its amount (for a buy and a sell in one
  // transaction the net is tiny, so this is the check that matters there)
  const keys2 = keys.map((k) => k.pubkey);
  const acct = new Map();
  for (const b of [...(tx.meta.preTokenBalances || []), ...(tx.meta.postTokenBalances || [])]) acct.set(keys2[b.accountIndex], [b.mint, b.uiTokenAmount.decimals]);
  const ixs = [...tx.transaction.message.instructions, ...(tx.meta.innerInstructions || []).flatMap((x) => x.instructions)];
  const moved = [];
  for (const ix of ixs) {
    const p = ix.parsed;
    if (!p || typeof p !== "object" || (p.type !== "transfer" && p.type !== "transferChecked")) continue;
    const i = p.info;
    if (p.type === "transferChecked") { if (i.mint === mint) moved.push(num(i.tokenAmount.uiAmountString)); }
    else if (i.amount !== undefined) { const m = acct.get(i.source) || acct.get(i.destination); if (m && m[0] === mint) moved.push(Number(i.amount) / 10 ** m[1]); }
  }
  const legAmts = mine.map((t) => (t.attributes.from_token_address === mint ? num(t.attributes.from_token_amount) : num(t.attributes.to_token_amount)));
  // the pool's own token accounts: the owner (not the signer) holding both traded tokens with the
  // largest value after this transaction, priced from this trade's own amounts
  const price = { [a.from_token_address]: num(a.volume_in_usd) / num(a.from_token_amount), [a.to_token_address]: num(a.volume_in_usd) / num(a.to_token_amount) };
  const hold = new Map();
  for (const b of tx.meta.postTokenBalances || []) {
    if (!b.owner || b.owner === wallet || !(b.mint in price) || !Number.isFinite(price[b.mint])) continue;
    const h = hold.get(b.owner) || {};
    h[b.mint] = (h[b.mint] || 0) + num(b.uiTokenAmount.uiAmountString);
    hold.set(b.owner, h);
  }
  let vaultUsd = null;
  for (const h of hold.values()) {
    const ms = Object.keys(h);
    if (ms.length === 2) { const v = ms.reduce((s, m) => s + h[m] * price[m], 0); if (vaultUsd === null || v > vaultUsd) vaultUsd = v; }
  }
  const legsSeen = legAmts.filter((x) => moved.some((y) => Math.abs(y - x) <= 0.01 * x)).length;
  return {
    found: true, ok: tx.meta.err === null, slot: tx.slot, signed: signers.includes(wallet),
    mint, want, legs: mine.length, sides: [...new Set(mine.map((t) => t.attributes.kind))].join(" + "),
    // pool side = Coingecko's per-pool record; the trader side can differ when one order is split across pools
    amountMatch: mint ? poolSide.length > 0 : null, legsSeen, vaultUsd,
    atSigner: traderSide.includes(wallet),
  };
}
