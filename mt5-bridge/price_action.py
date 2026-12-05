"""Unified price-action engine (M15): structure + displacement + zones + premium/discount + liquidity.

The model (one entry model, two flavours), evaluated on CLOSED candles only:

  1. STRUCTURE   swing pivots (ATR-filtered zigzag) give the trend: higher highs/higher lows = up, lower/lower = down.
  2. SHIFT       a closed candle breaks the last swing with DISPLACEMENT (big body, closes near its extreme):
                   BOS   = break WITH the trend (continuation)       CHoCH = first break AGAINST the trend (reversal)
  3. ZONE        the shift leaves footprints we can trade back into:
                   order block = the last opposing candle before the displacement,  FVG = a 3-candle imbalance
  4. LOCATION    buy only in DISCOUNT (lower half of the dealing range), sell only in PREMIUM (upper half)
  5. TRIGGER     the FIRST return into the untouched zone that closes with rejection (close back out of it, right colour)
  6. CONFLUENCE  a liquidity sweep inside the leg that made the shift is noted (strongest version of the idea)

Stop = beyond the zone (or beyond the sweep extreme), target = 2R fallback; strategies.py then retargets to the nearest
key level (previous day/week high/low, Asia range, swing pools) and scores the signal. Nothing here looks past bar i.
"""
import patterns as P

LOOKBACK_EVENT = 14        # a shift stays tradable for this many bars
MIN_BODY_ATR = 0.9         # displacement: body >= this many ATRs ...
MIN_CLOSE_POS = 0.65       # ... and the close is in the outer 35% of the candle's range
FVG_MIN_ATR = 0.25


def _cache(s):
    return s.__dict__.setdefault("_pa_events", {})


def events_at(s, e):
    """Structure shifts completed by the close of bar e: [{side, kind ('bos'|'choch'), level, origin, e}]. Cached per bar."""
    c = _cache(s)
    if e in c:
        return c[e]
    out = []
    a = s.atr[e]
    if e >= 40 and a:
        piv = s.pivots_at(e, lookback=140)
        hs = [p for p in piv if p[2] == "H"]
        ls = [p for p in piv if p[2] == "L"]
        if len(hs) >= 2 and len(ls) >= 2:
            up = hs[-1][1] > hs[-2][1] and ls[-1][1] > ls[-2][1]
            down = hs[-1][1] < hs[-2][1] and ls[-1][1] < ls[-2][1]
            rng = s.h[e] - s.l[e]
            body = s.c[e] - s.o[e]
            if rng > 0 and abs(body) >= MIN_BODY_ATR * a:
                last_h, last_l = hs[-1], ls[-1]
                if body > 0 and (s.c[e] - s.l[e]) / rng >= MIN_CLOSE_POS and s.c[e] > last_h[1] and s.c[e - 1] <= last_h[1]:
                    out.append({"side": "buy", "kind": "bos" if up else "choch" if down else "bos", "level": last_h[1], "e": e,
                                "origin": min(s.l[last_l[0]:e + 1]), "trend": "up" if up else "down" if down else "mixed"})
                if body < 0 and (s.h[e] - s.c[e]) / rng >= MIN_CLOSE_POS and s.c[e] < last_l[1] and s.c[e - 1] >= last_l[1]:
                    out.append({"side": "sell", "kind": "bos" if down else "choch" if up else "bos", "level": last_l[1], "e": e,
                                "origin": max(s.h[last_h[0]:e + 1]), "trend": "up" if up else "down" if down else "mixed"})
    c[e] = out
    return out


def zones_for(s, ev):
    """Order block + fair value gaps left by a shift event (all known at ev['e'])."""
    e, side, a = ev["e"], ev["side"], s.atr[ev["e"]]
    zones = []
    for k in range(e - 1, max(e - 9, 0), -1):                 # order block: last opposing candle before the displacement
        if (side == "buy" and s.c[k] < s.o[k]) or (side == "sell" and s.c[k] > s.o[k]):
            zones.append({"kind": "Order block", "lo": s.l[k], "hi": s.h[k], "i": k})
            break
    for b in (e - 1, e):                                      # fair value gap: 3-candle imbalance around the move
        if b < 2:
            continue
        if side == "buy" and s.l[b] - s.h[b - 2] >= FVG_MIN_ATR * a:
            zones.append({"kind": "Fair value gap", "lo": s.h[b - 2], "hi": s.l[b], "i": b - 1})
        if side == "sell" and s.l[b - 2] - s.h[b] >= FVG_MIN_ATR * a:
            zones.append({"kind": "Fair value gap", "lo": s.h[b], "hi": s.l[b - 2], "i": b - 1})
    return zones


def _swept(s, ev, extra):
    """Did the leg that made the shift take out liquidity first? -> (label, price) or None."""
    e, side = ev["e"], ev["side"]
    lo_i = max(0, e - 12)
    # a level is only liquidity if it was still UNTAKEN when the leg started (an older low that price already broke is not a sweep)
    untaken_low = lambda p: lo_i <= p[0] + 1 or min(s.l[p[0] + 1:lo_i]) >= p[1]
    untaken_high = lambda p: lo_i <= p[0] + 1 or max(s.h[p[0] + 1:lo_i]) <= p[1]
    if side == "buy":
        low = min(s.l[lo_i:e + 1])
        for p in s.pivots_at(e, lookback=140):
            if p[2] == "L" and p[0] < e - 3 and low < p[1] - 0.05 * s.atr[e] and p[1] < ev["level"] and untaken_low(p):
                return "swing low", p[1], low
        for x in extra or []:
            if x["kind"] == "low" and low < x["price"] - 0.05 * s.atr[e] and s.c[e] > x["price"]:
                return x["label"].lower(), x["price"], low
    else:
        high = max(s.h[lo_i:e + 1])
        for p in s.pivots_at(e, lookback=140):
            if p[2] == "H" and p[0] < e - 3 and high > p[1] + 0.05 * s.atr[e] and p[1] > ev["level"] and untaken_high(p):
                return "swing high", p[1], high
        for x in extra or []:
            if x["kind"] == "high" and high > x["price"] + 0.05 * s.atr[e] and s.c[e] < x["price"]:
                return x["label"].lower(), x["price"], high
    return None


def signals(s: P.Series, i: int, extra=None):
    """Entry candidates at bar i (see module docstring). Each carries setup = pa_bos_zone | pa_choch_zone."""
    if i < 60 or not s.atr[i]:
        return []
    a = s.atr[i]
    out, used = [], set()
    for e in range(i - 1, max(i - LOOKBACK_EVENT, 40) - 1, -1):
        for ev in events_at(s, e):
            side = ev["side"]
            for z in zones_for(s, ev):
                key = (side, round(z["lo"], 2), round(z["hi"], 2))
                if key in used:
                    continue
                span = range(e + 1, i)
                if side == "buy":
                    untouched = all(s.l[j] > z["hi"] for j in span)
                    broken = any(s.c[j] < z["lo"] for j in span)
                    touch = s.l[i] <= z["hi"] and s.c[i] > z["lo"]
                    reject = s.c[i] > s.o[i] and s.c[i] >= (z["lo"] + z["hi"]) / 2
                    top = max(max(s.h[e:i + 1]), ev["level"])
                    eq = (ev["origin"] + top) / 2
                    where_ok = (z["lo"] + z["hi"]) / 2 <= eq
                else:
                    untouched = all(s.h[j] < z["lo"] for j in span)
                    broken = any(s.c[j] > z["hi"] for j in span)
                    touch = s.h[i] >= z["lo"] and s.c[i] < z["hi"]
                    reject = s.c[i] < s.o[i] and s.c[i] <= (z["lo"] + z["hi"]) / 2
                    bottom = min(min(s.l[e:i + 1]), ev["level"])
                    eq = (ev["origin"] + bottom) / 2
                    where_ok = (z["lo"] + z["hi"]) / 2 >= eq
                if broken or not untouched or not touch or not reject or not where_ok:
                    continue
                sw = _swept(s, ev, extra)
                entry = s.c[i]
                if side == "buy":
                    sl = (min(z["lo"], sw[2]) if sw else z["lo"]) - 0.3 * a
                else:
                    sl = (max(z["hi"], sw[2]) if sw else z["hi"]) + 0.3 * a
                risk = abs(entry - sl)
                if risk < 0.4 * a or risk > 3.5 * a:
                    continue
                tp = entry + (2 if side == "buy" else -2) * risk
                used.add(key)
                kind = ev["kind"]
                out.append({
                    "setup": f"pa_{kind}_zone", "side": side, "entry": entry, "sl": sl, "tp": tp,
                    "reasons": [
                        f"{'Break of structure' if kind == 'bos' else 'Change of character'}: closed {'above' if side == 'buy' else 'below'} {ev['level']:.2f} with displacement "
                        f"({'continuation of the ' + ev['trend'] + 'trend' if kind == 'bos' else 'first break against the ' + ev['trend'] + 'trend'})",
                        f"First return into the {z['kind'].lower()} {z['lo']:.2f}-{z['hi']:.2f}, rejected on a closed candle",
                        f"Location: {'discount' if side == 'buy' else 'premium'} of the dealing range (equilibrium {eq:.2f})",
                    ] + ([f"Confluence: the leg swept {sw[0]} {sw[1]:.2f} first (stops taken)"] if sw else []),
                    "points": [{"i": z["i"], "price": z["lo"] if side == "buy" else z["hi"], "label": z["kind"]}, {"i": e, "price": ev["level"], "label": "BOS" if kind == "bos" else "CHoCH"}],
                    "level": (z["lo"] + z["hi"]) / 2, "level_label": z["kind"], "equal": False, "swept": bool(sw), "event_bar": e,
                })
    return out
