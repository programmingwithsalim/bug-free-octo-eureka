"""Price Action Trend-Pullback indicator (the charted indicator).

  Trend     read from market structure (ATR-filtered swing pivots). A CLOSE beyond the last swing high/low is a
            BOS (break of structure = continuation) or a CHoCH (change of character = reversal), drawn on the broken level.
  Pullback  longs only while price is in the LOWER half of the recent range, shorts only in the UPPER half.
  Trigger   in the direction of the trend: a liquidity sweep and reclaim, an engulfing candle, or a pin bar.
  Signal    at the CLOSE of the trigger candle (green triangle below the bar = long, red above = short) with a stop
            beyond the trigger candle/sweep and targets at 1R and 2R (or the nearest key level, see strategies.py).
  Tracking  ONE trade at a time: no new signal until the open trade has hit its stop or target.

Strictly causal: nothing at bar i looks at bars after i. Pure Python, no MT5.
"""
import patterns as P

RANGE_BARS = 40            # the "recent range" for the pullback test
MIN_RANGE_ATR = 2.0        # a range smaller than this is noise, not a trend leg
MIN_RISK_ATR, MAX_RISK_ATR = 0.5, 3.5
MAX_HOLD = 96              # bars (24h of M15): a trade that is still open then is closed at the candle close
TRIGGERS = {"Bullish engulfing": "Engulfing candle", "Bearish engulfing": "Engulfing candle",
            "Hammer / bullish pin bar": "Pin bar", "Shooting star / bearish pin bar": "Pin bar"}


def structure(s: P.Series):
    """Per-bar trend (+1 up / -1 down / 0 unknown) and the BOS/CHoCH events, computed once per Series (causal)."""
    cached = s.__dict__.get("_pa2")
    if cached is not None:
        return cached
    trend, events = [0] * s.n, []
    cur = 0
    broken_h, broken_l = set(), set()
    for i in range(45, s.n):
        piv = s.pivots_at(i, lookback=140)
        hs = [p for p in piv if p[2] == "H"]
        ls = [p for p in piv if p[2] == "L"]
        c = s.c[i]
        if hs and hs[-1][0] not in broken_h and c > hs[-1][1]:
            broken_h.add(hs[-1][0])
            events.append({"i": i, "kind": "BOS" if cur == 1 else "CHoCH" if cur == -1 else "BOS", "dir": "up", "level": hs[-1][1], "level_i": hs[-1][0]})
            cur = 1
        elif ls and ls[-1][0] not in broken_l and c < ls[-1][1]:
            broken_l.add(ls[-1][0])
            events.append({"i": i, "kind": "BOS" if cur == -1 else "CHoCH" if cur == 1 else "BOS", "dir": "down", "level": ls[-1][1], "level_i": ls[-1][0]})
            cur = -1
        trend[i] = cur
    out = {"trend": trend, "events": events, "ev_bars": {e["i"] for e in events}}
    s.__dict__["_pa2"] = out
    return out


def last_event(st, i):
    for e in reversed(st["events"]):
        if e["i"] <= i:
            return e
    return None


def signals(s: P.Series, i: int, extra=None):
    """At most one candidate at bar i (the trigger that completed on this closed candle)."""
    if i < 60 or not s.atr[i]:
        return []
    st = structure(s)
    tr = st["trend"][i - 1]
    if tr == 0 or i in st["ev_bars"]:
        return []                                               # no trend yet, or this very candle just broke structure
    a = s.atr[i]
    hi, lo = max(s.h[i - RANGE_BARS + 1:i + 1]), min(s.l[i - RANGE_BARS + 1:i + 1])
    if hi - lo < MIN_RANGE_ATR * a:
        return []
    pos = (s.c[i] - lo) / (hi - lo)
    side = "buy" if tr == 1 else "sell"
    if (side == "buy" and pos > 0.5) or (side == "sell" and pos < 0.5):
        return []                                               # not a pullback: wrong half of the range
    entry, sl, name = s.c[i], None, None
    piv = s.pivots_at(i, lookback=140)
    sweep = next((c for c in P.sweep_signals(s, i, piv, extra) if c["setup"] == "sweep_reject" and c["side"] == side), None)
    if sweep:
        sl, name = sweep["sl"], "Liquidity sweep & reclaim"
    else:
        for c in P.candle_signals(s, i):
            if c["side"] == side and c["name"] in TRIGGERS:
                name = TRIGGERS[c["name"]]
                lows = [s.l[i], s.l[i - 1]] if "ngulf" in c["name"] else [s.l[i]]
                highs = [s.h[i], s.h[i - 1]] if "ngulf" in c["name"] else [s.h[i]]
                sl = min(lows) - 0.25 * a if side == "buy" else max(highs) + 0.25 * a
                break
    if not name:
        return []
    risk = abs(entry - sl)
    if not (MIN_RISK_ATR * a <= risk <= MAX_RISK_ATR * a):
        return []
    tp = entry + (2 if side == "buy" else -2) * risk
    ev = last_event(st, i)
    up = tr == 1
    reasons = [
        f"{'Uptrend' if up else 'Downtrend'}: last {ev['kind']} ({'CHoCH = reversal' if ev['kind'] == 'CHoCH' else 'BOS = continuation'}) at {ev['level']:.2f}" if ev else f"{'Uptrend' if up else 'Downtrend'} from structure",
        f"Pullback: price in the {'lower' if up else 'upper'} {pos * 100 if up else (1 - pos) * 100:.0f}% of the recent {RANGE_BARS}-bar range",
        f"Trigger: {name} on a closed candle, in the direction of the trend",
    ]
    return [{
        "setup": "pa_pullback", "side": side, "entry": entry, "sl": sl, "tp": tp, "reasons": reasons, "trigger": name, "trend": "up" if up else "down",
        "points": [{"i": ev["level_i"], "price": ev["level"], "label": ev["kind"]}] if ev else [],
        "level": hi if up else lo, "level_label": "Range high" if up else "Range low", "equal": False, "swept": bool(sweep),
    }]


def _track(s, sig, j, state):
    """Advance one tracked trade over bar j (entry at the NEXT candle's open, stop first on ties). Returns outcome dict or None."""
    d = 1 if sig["side"] == "buy" else -1
    if state.get("entry") is None:
        entry = s.o[j]
        risk = (entry - sig["sl"]) * d
        if risk <= 0.1 * s.atr[sig["i"]] or (sig["tp"] - entry) * d <= 0:
            return {"status": "skipped", "r": 0.0, "bar": j}
        state.update(entry=entry, risk=risk)
    entry, risk = state["entry"], state["risk"]
    if (s.l[j] <= sig["sl"]) if d > 0 else (s.h[j] >= sig["sl"]):
        return {"status": "sl", "r": -1.0, "bar": j}
    if (s.h[j] >= sig["tp"]) if d > 0 else (s.l[j] <= sig["tp"]):
        return {"status": "tp", "r": (sig["tp"] - entry) * d / risk, "bar": j}
    if j - sig["i"] >= MAX_HOLD:                                   # neither hit within a day: close it at the candle close
        return {"status": "time", "r": (s.c[j] - entry) * d / risk, "bar": j}
    return None


def compute(ctx, start=None):
    """Run the indicator over the whole series with ONE trade tracked at a time.
    -> {events, signals[{i, time, side, entry, sl, tp, tp1, trigger, status, r, ...}], active}"""
    s = ctx.s
    st = structure(s)
    start = max(60, start or 0)
    sigs, active, state = [], None, {}
    for i in range(start, s.n):
        if active is not None:
            out = _track(s, active, i, state) if i > active["i"] else None
            if out:
                active["status"], active["r"], active["end"] = out["status"], out["r"], s.t[out["bar"]]
                active, state = None, {}
            continue
        for cand in signals(s, i, ctx.key_levels(i)):
            r = ctx.read(i)
            risk = abs(cand["entry"] - cand["sl"])
            sig = {**cand, "i": i, "time": s.t[i], "close_time": s.t[i] + ctx.tfs, "risk": risk, "rr": 2.0, "status": "open", "r": None, "score": 0,
                   "tp1": cand["entry"] + (1 if cand["side"] == "buy" else -1) * risk, "atr": s.atr[i], "mode": "trend",
                   "bias": {"bias": r["bias"], "regime": r["regime"], "h4": (r.get("h4") or {}).get("trend"), "h1": (r.get("h1") or {}).get("trend"),
                            "agrees": bool(r["ok"] and ((r["bias"] == "bullish") == (cand["side"] == "buy")) and r["bias"] != "neutral")}}
            sigs.append(sig)
            active, state = sig, {}
            break
    return {"events": st["events"], "signals": sigs, "active": active}
