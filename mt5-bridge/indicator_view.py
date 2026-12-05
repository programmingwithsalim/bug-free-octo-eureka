"""Chart data for the price-action indicator: candles, BOS/CHoCH lines, signals with SL/TP and their tracked outcome.

python indicator_view.py --data-dir data [--symbol XAUUSDm] [--bars 400]   -> prints one JSON document
"""
import argparse
import json
import sys
import time

import bias as BIAS
import history as H
import pa_indicator as PI
import patterns as P
import strategies as S

SIG_KEYS = ("side", "entry", "sl", "tp", "tp1", "trigger", "trend", "status", "r", "swept", "level", "level_label")


def build_view(ctx: S.Context, bars=400):
    """Everything the chart needs for the last `bars` candles (the indicator is run over that window, one trade at a time)."""
    s = ctx.s
    start = max(60, s.n - bars)
    out = PI.compute(ctx, start=start)
    sigs = []
    for sg in out["signals"]:
        rec = {k: sg.get(k) for k in SIG_KEYS}
        rec.update(time=sg["time"], close_time=sg["close_time"], end=sg.get("end"), reasons=sg["reasons"], agrees=sg["bias"]["agrees"],
                   h4=sg["bias"]["h4"], h1=sg["bias"]["h1"], points=[{"t": s.t[p["i"]], "price": p["price"], "label": p["label"]} for p in sg["points"]])
        sigs.append(rec)
    resolved = [x for x in sigs if x["status"] in ("tp", "sl", "time")]
    wins = [x for x in resolved if (x["r"] or 0) > 0]
    snap = S.snapshot(ctx, s.n - 1)
    st = PI.structure(s)
    return {
        "ok": True, "bars": s.n - start, "from": s.t[start], "to": s.t[-1], "tf": ctx.tf,
        "candles": [[s.t[i], s.o[i], s.h[i], s.l[i], s.c[i]] for i in range(start, s.n)],
        "events": [{"t": s.t[e["i"]], "level": e["level"], "level_t": s.t[e["level_i"]], "kind": e["kind"], "dir": e["dir"]} for e in out["events"] if e["i"] >= start],
        "signals": sigs,
        "trend": "up" if st["trend"][-1] == 1 else "down" if st["trend"][-1] == -1 else "none",
        "summary": {"n": len(resolved), "wins": len(wins), "sum_r": round(sum((x["r"] or 0) for x in resolved), 2), "open": sum(1 for x in sigs if x["status"] == "open")},
        "snapshot": {k: snap[k] for k in ("price", "bias", "strength", "regime", "mode", "why", "action", "atr")},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--symbol", default="XAUUSDm")
    ap.add_argument("--bars", type=int, default=400)
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    import MetaTrader5 as mt5
    if not mt5.initialize():
        print(json.dumps({"ok": False, "error": f"Cannot connect to MT5 ({mt5.last_error()}). Open MetaTrader 5 and log in."}))
        sys.exit(1)
    try:
        now = time.time()
        m15 = H.get_rows(mt5, a.data_dir, a.symbol, "M15", 25, now)
        h1 = H.get_rows(mt5, a.data_dir, a.symbol, "H1", 120, now)
        h4 = H.get_rows(mt5, a.data_dir, a.symbol, "H4", 300, now)
    finally:
        mt5.shutdown()
    if len(m15) < 300 or len(h1) < 60 or len(h4) < 40:
        print(json.dumps({"ok": False, "error": f"Not enough {a.symbol} history from MT5 (M15 {len(m15)}, H1 {len(h1)}, H4 {len(h4)})."}))
        sys.exit(1)
    ctx = S.Context(P.Series(m15), S.ENTRY_TF, htf=BIAS.HTF(P.Series(h1), P.Series(h4)), symbol=a.symbol)
    print(json.dumps(build_view(ctx, max(100, min(a.bars, 1500)))))


if __name__ == "__main__":
    main()
