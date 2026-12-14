# Echo Volume

**How much of a Solana pool's volume comes straight back to the wallet that made it?**

Paste a pool or token address. Echo Volume pulls the pool's latest trades from the Coingecko API, nets them out wallet by wallet and transaction by transaction, and shows how much of the volume moved a position and how much only went in and out. Then it reads those trades back from Solana: on 80 sampled trades, every signer matched the wallet Coingecko names and every swap leg showed up as a token transfer of the reported amount.

- Live app: https://realcdh.github.io/echo-volume/ (static site, no backend, no key needed)
- Demo video (under 3 minutes): https://youtu.be/7eIosbB1V0A
- Built for Long Tail (Coingecko × Superteam), Trading & Financial Markets track, December 2026.

![Pool check](docs/shots/check.png)

## Why

Traders read volume as demand: where the money is, how easy it will be to get out, whether a move is real. A wallet that buys $10K of a token and sells it back a minute later adds $20K of volume and leaves nothing behind. Volume rankings and volume-to-liquidity ratios count it in full.

Two measures, both from the pool's trades as Coingecko records them. **Echo share** is the part of the volume that went back to the wallet it came from: per wallet, 2 × the smaller of what it bought and sold, over total volume. **Same-transaction round trips** are trades where one signer sold into the pool and bought back inside a single transaction.

Where it fits: you see a token near the top of a volume list and are about to size an entry off its volume or its volume-to-liquidity ratio. Paste the pool first. If the verdict says "Mostly echo", the volume says nothing about how many people will be on the other side of your exit.

We measured it on 10 Dec 2026 (snapshot 08:18–08:51 UTC, established pools re-read 08:52–08:55 UTC; up to the last 300 trades of every pool from the Coingecko onchain API):

| Cohort | Pools | Median echo share | Pools at 90%+ echo | Median share sold and bought back in the same transaction |
|---|---|---|---|---|
| Established pools: SOL/USDC (Orca, Meteora, Humidifi, Raydium CLMM), USDT/USDC, cbBTC/USDC, cbBTC/WBTC, WBTC/SOL, WETH/SOL, JUP, BONK, WIF, RAY, JTO, PYTH, ORCA | 16 | 40% | 0 | 0% |
| Coingecko trending pools (pages 1–5) | 99 | 27% | 3 | 0% |
| Top 40 pools by 24h volume, minus the 8 major-asset pairs | 32 | 99% | 27 | 100% |

What that means:

- **Most of the volume leaderboard is round trips.** Of $720M reported 24h volume across Solana's top 40 pools, $445M (62%) sat in 27 pools whose latest trades were mostly one signer selling into the pool and buying back *inside the same transaction*. Nothing else can trade between those two legs, so the signer ends where it started, less fees. 7 of the top 10 pools by volume look like this. Some of those windows cover only minutes of a busy day; counting only pools whose last 300 trades ran at 10% or more of their 24h-average dollar pace, it is still 19 pools and $278M (39%).
- **The chain fills in liquidity.** For 22 of those 27 pools Coingecko's liquidity field was $0 or empty, and the chain can fill that gap: the 8 such pools we sampled held $126K–$204K each, so their reported daily volume was 47 to 142 times what they hold.
- **Re-ranked by volume that moved positions, few leaders keep their place.** Of the 10 biggest pools by volume, 6 have a trade window long enough to re-rank; only 2 of those stay in the top 10, and both are stablecoin or SOL/USDC pools.
- **Coingecko's trending list holds up.** Median echo 27%, and 2 of 99 pools got most of their volume from same-transaction round trips.
- **Even blue chips trade both ways.** SOL/USDC and the other established pools sit around 40%: arbitrage and market-making bots. That is normal, so the app only calls a pool inflated above 50% (the established upper quartile).

## What it does

1. **Check a pool.** Paste a pool address or a token mint (a mint resolves to its most-traded pool). You get a plain verdict, the echo share, the share sold and bought back in one transaction, the volume left after echo, and the pool's reported 24h volume against its liquidity.
2. **See who.** A bar splits the volume by wallet: echo in orange, position-moving volume in green. A table lists the wallets with what each bought, sold and netted, each linked to Solscan.
3. **Check the numbers on Solana.** One button reads three of the trades back from a Solana RPC node (`getTransaction`). For each it shows whether the wallet Coingecko names signed it and whether the pool's token balance moved by the amount Coingecko reports. When the pool has same-transaction round trips, one of the three is such a transaction, and the page looks for both swap legs among the transaction's token transfers.
4. **Today's study.** The same measures across the trending list, the volume leaders and established pools, with the top 20 by volume re-ranked by volume that moved positions.

**The measures.**
- *Echo share.* For each wallet in the window, echo = 2 × min(bought, sold); echo share = total echo ÷ total volume. A wallet that only buys or only sells has none. Wash trades, sandwich bots and in-and-out bots all count, and we do not try to tell them apart, since none of them builds or leaves a position.
- *Same-transaction round trips.* Volume in transactions where one signer both sold and bought in the pool.
- *Verdict thresholds* come from the study: "Normal range" below 50% echo (upper quartile of established pools, rounded up), "Inflated" from 50%, "Mostly echo" from 90% (reported volume at least 10× what moved positions) or when most volume is same-transaction round trips.

## Are the numbers right?

Four checks, all in `data/`:

1. **Against the chain.** 80 trades sampled from 40 random pools (seed 7) and read back from `api.mainnet-beta.solana.com`. All 80 transactions exist and succeeded, and 80/80 were signed by the wallet Coingecko names. In 69/69 single swaps the pool's token balance moved by the amount Coingecko reports (largest gap 0.05%), and the amount shows up as a token transfer. 11 sampled transactions held a sell and a buy by the same signer; in 11/11 both legs show up as token transfers of the reported amounts (within 1%). Their net is tiny and does not match the pool's net change, because the pool keeps the swap fees. In 42 of 80 the signer's own token balance did not move by the reported amount: bots route the output to accounts other addresses own, which is why the check reads the pool side. (`study/verify_onchain.py`)
2. **Against a figure Coingecko aggregates separately.** Echo share (from trades) and 24h trades per unique trader (from the pool endpoint) rank pools alike: Spearman 0.53 over 112 distinct pools, 0.44 within the trending list alone. 22 pools reporting 1,950–2,050 unique traders, an apparent cap, are left out. Both come from the same trading activity, so this is a consistency check, not independent proof.
3. **Liquidity against the chain.** From the same transactions we read the pool's own token accounts (the owner holding both traded tokens, priced at that trade). For 27 of 31 sampled pools with a Coingecko liquidity figure the chain value is within 5% of it; the four outside are three pumpswap pools at 5–9% and one Orca BONK/SOL pool at 4.2×. All 8 sampled pools Coingecko listed under $1K held $126K–$204K on chain.
4. **Against window size.** Recomputed on only the latest 50 and 100 trades, the leaders' median stays at 97% and 98%; established 39% and 34%; trending falls to 6% and 14% (quieter pools need a longer window for a wallet to come back). The leader result does not depend on the window.

Mistakes we made on the way, kept in `data/history/`:
- Our first baseline took each blue-chip token's pool with the largest stated reserve. For SOL that was a MONERO/SOL pool on Raydium CLMM claiming $1.93B of liquidity, with 7 traders in 24h and 99.99% echo. Baselines now use the pool with the most traders (`snapshot_…_bluechip_by_reserve.json`).
- Our first chain checks compared the signer's own token balance: 43/80 per leg, 38/80 netted per transaction (`verify_1…`, `verify_2…`).
- The next one accepted any account whose change matched the net within 1% of the larger leg, which passed every buy-and-sell transaction trivially, since their net is under 1% of a leg (`verify_3…`, 80/80). An outside review caught it; the current check looks for each leg as a token transfer instead.
- Some 2026 transactions are version 1; `maxSupportedTransactionVersion: 0` rejected them.

## How Coingecko API is used

Coingecko data is the whole market input; there is no other price or trade source.

| Endpoint | Fields used | For |
|---|---|---|
| `/onchain/networks/solana/pools/{pool}/trades` | `tx_hash`, `tx_from_address`, `kind`, `volume_in_usd`, token amounts, `block_timestamp` | Echo share, same-transaction round trips, wallet table, chain check |
| `/onchain/networks/solana/pools/{pool}` | `reserve_in_usd`, `volume_usd.h24`, `transactions.h24` | Liquidity, reported volume, trades per trader |
| `/onchain/networks/solana/tokens/{mint}/pools` | `transactions.h24.unique_traders` | Resolve a token to its most-traded pool |
| `/onchain/networks/solana/trending_pools` | pool list and rank | Study cohort |
| `/onchain/networks/solana/pools?sort=h24_volume_usd_desc` | pool list | Study cohort and re-ranking |
| `/onchain/networks/solana/pools/multi/{addresses}` | price, liquidity | Follow-up reads hours later |
| `/simple/price?ids=solana` | SOL in USD | Reference price recorded with the snapshot |

The page and the scripts call the keyless public onchain API (`api.geckoterminal.com/api/v2`, Coingecko's onchain data on the same paths as `/api/v3/onchain`). With a Demo key (saved in the page, or `COINGECKO_API_KEY` for the scripts) they use `api.coingecko.com`; with `COINGECKO_PLAN=pro`, `pro-api.coingecko.com`. No key is in the repo or the page. "Data by Coingecko API" with a link sits under every result.

## How Solana is used

- **Onchain data.** Every number is Solana DEX activity: pools on pumpswap, Raydium, Orca, Meteora, Humidifi and others, and the signer of each swap.
- **Chain check.** `getTransaction` over Solana JSON-RPC, in the page (`solana-rpc.publicnode.com`, because `api.mainnet-beta.solana.com` refuses browser requests) and in `study/verify_onchain.py` (`api.mainnet-beta.solana.com` by default). From each transaction it reads the signers, every SPL token transfer (top level and inner instructions), and per-owner token balances (`preTokenBalances` / `postTokenBalances`), and compares them with Coingecko's records.
- **Liquidity from the chain.** The same transaction holds the pool's token accounts after the swap, so the page shows what the pool actually held next to Coingecko's liquidity figure. That is how the $0-liquidity pools above turned out to hold six figures.
- Wallets and transactions link to Solscan.

## Run it

The site is static:

```bash
git clone https://github.com/realcdh/echo-volume && cd echo-volume/docs
python3 -m http.server 8000   # open http://localhost:8000
```

Reproduce the study (Python 3.9+, standard library only; about 160 API calls, 20–40 minutes keyless because of rate limits):

```bash
cp .env.example .env            # optional: COINGECKO_API_KEY, COINGECKO_PLAN, SOLANA_RPC
set -a; . ./.env; set +a
T=$(date -u +%Y%m%dT%H%MZ)
python3 study/snapshot.py data/snapshot_$T.json             # three cohorts, last 300 trades each
python3 study/verify_onchain.py data/snapshot_${T}_trades.json data/verify_$T.json 2 40
python3 study/follow.py data/snapshot_$T.json data/follow_${T}_3h.json   # run again hours later
python3 study/analyze.py data/snapshot_$T.json --verify data/verify_$T.json --follow data/follow_${T}_*.json
```

`analyze.py` writes `docs/data/study.json` (the page's study section) and `data/report.json`. `python3 study/test_echo.py` checks the two measures on hand-made trades.

## Limits

- **Window.** Up to 300 latest trades per pool (fewer for quiet pools): minutes for busy pools, hours for quiet ones (median 26 min established, 34 min leaders, 3.1 h trending).
- **A floor.** A trader who buys from one address and sells from another is not caught. Echo share understates.
- **Not intent.** High echo is not proof of manipulation; market makers and arbitrage bots trade both ways too. Same-transaction round trips are the clear case.
- **The window is not the whole day.** For the median volume leader the last 300 trades ran at 36% of its 24h-average dollar pace, so the 24h figure includes hours we did not see. "Rank by moved volume" applies the window's echo share to the reported 24h volume, and pools whose window ran under 10% of that pace (9 of 32) are not re-ranked. 19 of the 27 round-trip pools, holding $278M of the $445M, pass that bar.
- **Rate limits.** The keyless API allows about 30 calls a minute per visitor; the page caches each response for 60 seconds and says so when it is limited.
- **Unique traders look capped.** 22 pools report 1,950–2,050 unique traders in 24h, so we use that field only as a cross-check and leave those out.
- **On-chain liquidity is an estimate.** The pool's accounts are picked as the owner, other than the signer, holding both traded tokens with the largest value, and priced at the trade's own amounts. It matched Coingecko within 5% for 27 of 31 pools; concentrated-liquidity pools can differ because the vault also holds out-of-range positions.
- **No price call.** An hour after the snapshot we re-read all 140 distinct pools (`study/follow.py`): 1 of 104 with a price at both times had halved, and echo share against the hour's price change gave Spearman 0.18. Echo Volume reads what volume is made of; it does not forecast price.
- One snapshot, one day. Not financial advice.

## What was built when

Everything here was written on 10 Dec 2026, during the hackathon, and shares no code with our Seeker track entry (Ka-Ching). AI coding tools (Claude Code) helped write the code and text; every number comes from the scripts in `study/` run on live data, and the raw files are in `data/`.

## Licence

MIT
