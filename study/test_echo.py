"""python3 study/test_echo.py — checks the two measures on hand-made trades."""
from echo import echo_metrics
from analyze import atomic_share


def tr(tx, w, kind, usd):
    return {"attributes": {"tx_hash": tx, "tx_from_address": w, "kind": kind, "volume_in_usd": str(usd),
                           "block_timestamp": "2026-12-10T08:00:00Z"}}


# A buys 100 and sells 100 in one tx (all echo, all atomic); B only buys 200 (no echo).
m = echo_metrics([tr("t1", "A", "buy", 100), tr("t1", "A", "sell", 100), tr("t2", "B", "buy", 200)])
assert abs(m["echo_share"] - 0.5) < 1e-9, m
assert abs(m["atomic_share"] - 0.5) < 1e-9, m
# C buys 50 then sells 30 in separate txs: echo 60 of 80, atomic 0.
m = echo_metrics([tr("t3", "C", "buy", 50), tr("t4", "C", "sell", 30)])
assert abs(m["echo_share"] - 0.75) < 1e-9 and m["atomic_share"] == 0, m
# Same check on the compact raw rows analyze.py reads: [ts, tx, wallet, kind, usd, ...]
assert atomic_share([[0, "t1", "A", "buy", 100], [0, "t1", "A", "sell", 100], [0, "t2", "B", "buy", 200]]) == 0.5
print("ok")
