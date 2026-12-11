import { apiBase, resolvePool, trades, echoMetrics, verdict, verifyOnChain, pct, usd } from "./echo.js";

const $ = (id) => document.getElementById(id);
let TH = { elevated: 0.5, mostly_echo: 0.9 };
let lastTrades = [];
let lastMetrics = null;
let lastReserve = 0;

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const short = (a) => (a && a.length > 12 ? a.slice(0, 4) + "…" + a.slice(-4) : a);
const solscan = (a, kind = "account") => `https://solscan.io/${kind}/${a}`;
const fmtAmt = (x) => (Math.abs(x) < 1e-6 ? "0" : Math.abs(x) >= 1e4 ? x.toFixed(0) : x.toPrecision(5));
const fmtSpan = (m) => (m < 1 ? `${Math.round(m * 60)} s` : m < 90 ? `${m.toFixed(0)} min` : `${(m / 60).toFixed(1)} h`);

async function check(addr) {
  $("status").className = "status";
  $("status").textContent = "Reading the pool and its latest trades…";
  $("result").hidden = true;
  $("verify-out").innerHTML = "";
  try {
    const { pool, via, others } = await resolvePool(addr);
    const a = pool.attributes;
    const list = await trades(a.address);
    lastTrades = list;
    const m = echoMetrics(list);
    lastMetrics = m;
    const v = verdict(m, TH, parseFloat(a.reserve_in_usd) || 0);
    const reserve = parseFloat(a.reserve_in_usd) || 0;
    lastReserve = reserve;
    const vol24 = parseFloat(a.volume_usd?.h24) || 0;
    const dex = pool.relationships?.dex?.data?.id || "";
    $("r-name").textContent = a.name;
    $("r-sub").innerHTML = `${esc(dex)} · pool <a href="${solscan(a.address)}">${short(a.address)}</a>` +
      (via === "token" ? ` · most-traded of ${others + 1} pools for this token` : "") +
      ` · liquidity ${usd(reserve)}`;
    $("r-badge").className = "badge " + v.level;
    $("r-badge").textContent = { high: "Mostly echo", mid: "Inflated", low: "Normal range", thin: "Too thin" }[v.level];
    $("r-verdict").textContent = v.text;
    $("s-echo").textContent = pct(m.echoShare);
    $("s-echo").className = "v " + (m.echoShare >= TH.mostly_echo ? "echo" : m.echoShare < TH.elevated ? "real" : "");
    $("s-real").textContent = usd(m.total * (1 - m.echoShare));
    $("s-total").textContent = usd(m.total);
    $("s-trades").textContent = m.trades;
    $("s-top5").textContent = pct(m.top5Share);
    $("s-atomic").textContent = pct(m.atomicShare);
    $("s-atomic").className = "v " + (m.atomicShare >= 0.5 ? "echo" : m.atomicShare < 0.05 ? "real" : "");
    // Under $1 of listed liquidity the ratio is meaningless (a $0.0003 reserve gave "138883551.5×"): say so instead.
    const turn = vol24 / reserve;
    $("s-turn").textContent = reserve >= 1 ? `${turn.toLocaleString("en-US", { maximumFractionDigits: turn >= 100 ? 0 : 1 })}×` : "n/a";
    $("s-turn-n").textContent = reserve >= 1
      ? `${usd(vol24)} reported over 24h on ${usd(reserve)} of liquidity`
      : `${usd(vol24)} reported over 24h; Coingecko lists $0 liquidity for this pool`;
    // bar: echo vs position-moving, by wallet (top 12)
    const bars = $("bars");
    bars.innerHTML = "";
    for (const w of m.wallets.slice(0, 12)) {
      for (const [part, cls] of [[w.matched, "var(--echo)"], [w.vol - w.matched, "var(--real)"]]) {
        if (part <= 0) continue;
        const d = document.createElement("div");
        d.style.width = (100 * part / m.total) + "%";
        d.style.background = cls;
        d.style.borderRight = "1px solid #fff";
        d.title = `${short(w.wallet)} ${cls.includes("echo") ? "echo" : "net"} ${usd(part)}`;
        bars.appendChild(d);
      }
    }
    const tb = $("wallets").querySelector("tbody");
    tb.innerHTML = m.wallets.slice(0, 12).map((w) =>
      `<tr><td><a href="${solscan(w.wallet)}">${short(w.wallet)}</a></td><td>${w.n}</td><td>${usd(w.bought)}</td><td>${usd(w.sold)}</td>` +
      `<td class="${w.matched > 0 ? "echo" : ""}">${usd(w.matched)}</td><td>${usd(w.bought - w.sold)}</td></tr>`).join("");
    $("r-src").textContent = apiBase().label;
    $("r-span").textContent = `${m.trades} trades, ${fmtSpan(m.spanMin)}`;
    $("result").hidden = false;
    $("status").textContent = "";
    history.replaceState(null, "", `#pool=${a.address}`);
  } catch (e) {
    $("status").className = "status err";
    $("status").textContent = e.message;
  }
}

$("key-save").addEventListener("click", () => {
  const k = $("key").value.trim();
  if (k) localStorage.setItem("cg_demo_key", k); else localStorage.removeItem("cg_demo_key");
  $("key").value = "";
  $("key-note").textContent = k ? "Demo key saved in this browser. Calls now go to api.coingecko.com." : "Key removed. Using the keyless onchain API.";
});
if (localStorage.getItem("cg_demo_key")) $("key-note").textContent = "A Demo key is saved in this browser. Calls go to api.coingecko.com.";

$("form").addEventListener("submit", (e) => { e.preventDefault(); const v = $("addr").value.trim(); if (v) check(v); });

$("verify-btn").addEventListener("click", async () => {
  const out = $("verify-out");
  out.innerHTML = "";
  const btn = $("verify-btn");
  btn.disabled = true;
  // one trade per transaction; if the pool has same-transaction round trips, include one of them
  const seenTx = new Set();
  const uniq = [...lastTrades].sort(() => Math.random() - 0.5).filter((t) => !seenTx.has(t.attributes.tx_hash) && seenTx.add(t.attributes.tx_hash));
  const atomicOne = uniq.filter((t) => lastMetrics && lastMetrics.atomicTx.has(t.attributes.tx_hash)).slice(0, 1);
  let vaultShown = false;
  const pick = [...atomicOne, ...uniq.filter((t) => !atomicOne.includes(t))].slice(0, 3);
  for (const t of pick) {
    const li = document.createElement("li");
    li.textContent = `${short(t.attributes.tx_hash)} … reading from Solana`;
    out.appendChild(li);
    try {
      const r = await verifyOnChain(t, lastTrades);
      const a = t.attributes;
      li.innerHTML = r.found
        ? `<a href="${solscan(a.tx_hash, "tx")}">${short(a.tx_hash)}</a> slot ${r.slot} · ${r.ok ? "succeeded" : "failed"} · signed by ${short(a.tx_from_address)}: <b>${r.signed ? "yes" : "no"}</b>` +
          (r.amountMatch === null ? "" : r.legs > 1
            ? ` · <b>${r.sides}</b> by this signer in one transaction · swap legs found as token transfers of the amounts Coingecko reports: <b>${r.legsSeen} of ${r.legs}</b> (the two legs nearly cancel; the pool keeps the swap fee)`
            : ` · pool's token balance moved by the ${fmtAmt(Math.abs(r.want))} tokens Coingecko reports (within 1%): <b>${r.amountMatch ? "yes" : "no"}</b>${r.amountMatch && !r.atSigner ? " (the trader's tokens sit in an account another address owns)" : ""}`)
        : `${short(a.tx_hash)} not returned by this RPC node (it may have pruned it)`;
      if (r.found && r.vaultUsd !== null && !vaultShown) {
        vaultShown = true;
        const v = document.createElement("li");
        v.innerHTML = `Pool's own token accounts on chain after that transaction: <b>${usd(r.vaultUsd)}</b> (priced at that trade). Coingecko liquidity for this pool: <b>${usd(lastReserve)}</b>.`;
        out.appendChild(v);
      }
    } catch (e) {
      li.textContent = `${short(t.attributes.tx_hash)}: RPC error, ${e.message}`;
    }
  }
  btn.disabled = false;
});

// ---------- study ----------
function drawChart(study) {
  const svg = $("st-chart");
  const W = 720, H = 260, L = 110, R = 20, T = 18, B = 34;
  const names = ["established", "trending", "leaders"];
  const label = { established: "Established", leaders: "Volume leaders", trending: "Trending" };
  const x = (v) => L + v * (W - L - R);
  let s = "";
  for (let g = 0; g <= 1.0001; g += 0.25) s += `<line x1="${x(g)}" x2="${x(g)}" y1="${T}" y2="${H - B}" stroke="#eee"/><text x="${x(g)}" y="${H - 12}" font-size="12" text-anchor="middle" fill="#5d6470">${Math.round(g * 100)}%</text>`;
  names.forEach((n, i) => {
    const y = T + 30 + i * 70;
    const pts = study.cohorts[n].values;
    s += `<text x="${L - 10}" y="${y + 4}" font-size="13" text-anchor="end" fill="#14161a">${label[n]}</text>`;
    pts.forEach((v, j) => {
      const jit = ((j * 37) % 23) - 11;
      s += `<circle cx="${x(v)}" cy="${y + jit}" r="3.4" fill="${v >= TH.mostly_echo ? "#d9480f" : v < TH.elevated ? "#1c7c54" : "#b7791f"}" fill-opacity=".7"/>`;
    });
    const med = study.cohorts[n].median;
    s += `<line x1="${x(med)}" x2="${x(med)}" y1="${y - 18}" y2="${y + 18}" stroke="#14161a" stroke-width="2"/>`;
  });
  svg.innerHTML = s;
  $("st-cap").textContent = `Each dot is one pool: echo share of its last 300 trades. Black bar = cohort median. Green: inside the established range. Amber: above it. Orange: 90% or more. Volume leaders = top 40 by 24h volume, major-asset pairs moved to Established.`;
}

async function loadStudy() {
  try {
    const study = await (await fetch("data/study.json", { cache: "no-store" })).json();
    TH = study.thresholds;
    $("st-sub").textContent = study.subtitle;
    const lab = { established: "Established pools", trending: "Trending pools", leaders: "24h volume leaders" };
    $("st-cohorts").innerHTML = ["established", "trending", "leaders"].map((n) => {
      const c = study.cohorts[n];
      return `<div><span class="k">${lab[n]} · n=${c.n}</span><span class="v ${c.median >= TH.mostly_echo ? "echo" : c.median < TH.elevated ? "real" : ""}">${pct(c.median)}</span><span class="n">median echo share · ${c.mostly_echo} of ${c.n} pools at 90% or more</span></div>`;
    }).join("");
    drawChart(study);
    $("st-findings").innerHTML = study.findings.map((f) => `<div>${f}</div>`).join("");
    $("st-rank").querySelector("tbody").innerHTML = study.leaders_table.map((r) =>
      `<tr><td>${r.rank}</td><td class="name"><a href="#pool=${r.address}" data-addr="${r.address}">${esc(r.name)}</a> <span class="n">${esc(r.dex)}</span></td><td>${r.reserve_usd < 1 ? '<span class="echo">$0</span>' : usd(r.reserve_usd)}</td><td>${usd(r.vol24_usd)}</td>` +
      `<td class="${r.echo_share >= TH.mostly_echo ? "echo" : ""}">${pct(r.echo_share)}</td><td>${r.traders24 ?? "?"}</td><td>${r.rank_moved == null ? '<span class="n" title="last 300 trades ran under 10% of the 24h pace">window too short</span>' : `${r.rank_moved} <span class="n">(${r.rank_moved > r.rank ? "▼" : r.rank_moved < r.rank ? "▲" : "="}${Math.abs(r.rank_moved - r.rank) || ""})</span>`}</td></tr>`).join("");
    $("examples").innerHTML = "Try one from today's study: " + study.examples.map((e) => `<button type="button" data-addr="${e.address}">${esc(e.label)}</button>`).join("");
  } catch (e) {
    $("st-sub").textContent = "Study data not found.";
  }
}

document.addEventListener("click", (e) => {
  const a = e.target.closest("[data-addr]");
  if (!a) return;
  e.preventDefault();
  $("addr").value = a.dataset.addr;
  check(a.dataset.addr);
  $("check").scrollIntoView({ behavior: "smooth" });
});

loadStudy().then(() => {
  const m = location.hash.match(/pool=([1-9A-HJ-NP-Za-km-z]{32,44})/);
  if (m) { $("addr").value = m[1]; check(m[1]); }
});

