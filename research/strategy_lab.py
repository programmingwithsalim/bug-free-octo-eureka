"""Strategy lab: backtest popular day-trading strategies on 15-minute candles, honestly.

    python research/strategy_lab.py                         # BTCUSDT + PAXGUSDT (gold) from data/research/
    python research/strategy_lab.py --mt5 data/history/XAUUSDm_M15.json --market gold --cost 0.30
                                                           # your own Exness/MT5 gold history (spread in $)

Rules (the same for every strategy, so they can be compared):
  * a signal is decided on a CLOSED candle; the trade enters at the NEXT candle's open
  * every trade has a stop and a target placed at entry; if one candle touches both, the STOP is assumed hit
  * costs (spread + slippage) are paid on every trade
  * day trading only: max 8 hours, and everything is closed at the end of the session
    (gold: 16:30 New York, no weekend trading; Bitcoin: 00:00 UTC)
  * one trade at a time per strategy
  * in-sample = before 2025, out-of-sample = 2025 onwards (nothing was tuned on it)
Results are in R: +1R = you made what you risked, -1R = you lost what you risked.
"""
import argparse
import json
import math
import os
import random
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

OOS_START = pd.Timestamp("2025-01-01", tz="UTC")
MAX_BARS = 32                     # 8 hours of 15-minute bars


# ----------------------------------------------------------------------------- data

def load_csv(path):
    d = pd.read_csv(path)
    if "volume" not in d:
        d["volume"] = 1.0
    return d[["time", "open", "high", "low", "close", "volume"]]


def load_mt5_json(path):
    rows = json.load(open(path))
    d = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close"])
    d["volume"] = 1.0              # MT5 cache has no volume: VWAP becomes a time-weighted average
    return d


def ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().to_numpy()


def rsi(close, n=14):
    delta = np.diff(close, prepend=close[0])
    up = pd.Series(np.clip(delta, 0, None)).ewm(alpha=1 / n, adjust=False).mean()
    dn = pd.Series(np.clip(-delta, 0, None)).ewm(alpha=1 / n, adjust=False).mean()
    return (100 - 100 / (1 + up / dn.replace(0, np.nan))).fillna(50).to_numpy()


def atr(h, l, c, n=14):
    pc = np.roll(c, 1)
    pc[0] = c[0]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    return pd.Series(tr).ewm(alpha=1 / n, adjust=False).mean().to_numpy()


def htf_trend(d, rule, fast, slow):
    """Trend of a higher timeframe, known only once its candle has CLOSED. Returns +1/-1/0 per 15m bar."""
    x = d.set_index("dt")[["open", "high", "low", "close"]].resample(rule, label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    ef, es = ema(x.close.to_numpy(), fast), ema(x.close.to_numpy(), slow)
    sig = np.where((x.close.to_numpy() > es) & (ef > es), 1, np.where((x.close.to_numpy() < es) & (ef < es), -1, 0))
    known_at = x.index + pd.Timedelta(rule)            # value usable from the HTF candle's close
    s = pd.Series(sig, index=known_at)
    bar_close = d.dt + pd.Timedelta(minutes=15)
    return s.reindex(s.index.union(bar_close)).ffill().reindex(bar_close).fillna(0).to_numpy().astype(int)


@dataclass
class Market:
    name: str
    kind: str                     # "gold" or "crypto"
    cost_bps: float = 0.0         # round-trip cost as basis points of price
    cost_abs: float = 0.0         # or round-trip cost in price units (MT5 spread)


def prepare(d: pd.DataFrame, m: Market):
    d = d.copy()
    d["dt"] = pd.to_datetime(d.time, unit="s", utc=True)
    ny = d.dt.dt.tz_convert("America/New_York")
    ldn = d.dt.dt.tz_convert("Europe/London")
    d["ny_min"] = ny.dt.hour * 60 + ny.dt.minute
    d["ldn_min"] = ldn.dt.hour * 60 + ldn.dt.minute
    d["utc_min"] = d.dt.dt.hour * 60 + d.dt.dt.minute
    if m.kind == "gold":
        # real gold trades Sun 18:00 -> Fri 17:00 New York with a daily 17:00-18:00 break: drop everything else
        wd = ny.dt.weekday
        closed = (wd == 5) | ((wd == 4) & (d.ny_min >= 17 * 60)) | ((wd == 6) & (d.ny_min < 18 * 60)) | (
            (d.ny_min >= 17 * 60) & (d.ny_min < 18 * 60))
        d = d[~closed].reset_index(drop=True)
        ny = d.dt.dt.tz_convert("America/New_York")
        # a gold "day" runs from 18:00 New York to 16:30 the next afternoon
        d["session"] = (ny + pd.Timedelta(hours=6)).dt.date
        d["session_end"] = d.ny_min == 16 * 60 + 15                     # bar closing 16:30 NY: flatten
        d["can_enter"] = ~((d.ny_min >= 15 * 60 + 30) & (d.ny_min < 18 * 60))
    else:
        d["session"] = d.dt.dt.date
        d["session_end"] = d.utc_min == 23 * 60 + 45
        d["can_enter"] = d.utc_min < 22 * 60
    o, h, l, c, v = (d[k].to_numpy(float) for k in ["open", "high", "low", "close", "volume"])
    d["atr"] = atr(h, l, c)
    d["atr_ratio"] = d.atr / d.atr.rolling(480, min_periods=100).median()      # vs the last ~5 days
    for n in (9, 20, 21, 50, 200):
        d[f"ema{n}"] = ema(c, n)
    d["rsi"] = rsi(c)
    mid = pd.Series(c).rolling(20).mean()
    sd = pd.Series(c).rolling(20).std()
    d["bb_mid"], d["bb_up"], d["bb_lo"] = mid, mid + 2 * sd, mid - 2 * sd
    macd = ema(c, 12) - ema(c, 26)
    d["macd"], d["macd_sig"] = macd, ema(macd, 9)
    d["dc_hi"] = pd.Series(h).rolling(20).max().shift(1)
    d["dc_lo"] = pd.Series(l).rolling(20).min().shift(1)
    tp = (h + l + c) / 3
    g = d.groupby("session", sort=False)
    d["vwap"] = (pd.Series(tp * v).groupby(d.session).cumsum() / pd.Series(v).groupby(d.session).cumsum()).to_numpy()
    day = g.agg(hi=("high", "max"), lo=("low", "min"))
    prev = day.shift(1)
    d["pdh"] = d.session.map(prev.hi)
    d["pdl"] = d.session.map(prev.lo)
    d["h1"] = htf_trend(d, "1h", 20, 50)
    d["h4"] = htf_trend(d, "4h", 20, 50)
    d["oos"] = d.dt >= OOS_START
    return d.reset_index(drop=True)


# ----------------------------------------------------------------------------- strategies
# Each returns a list of (i, side, stop, target_kind, target_value); side +1 long / -1 short.
# target_kind "rr": target = entry + side * value * risk;  "px": fixed price.

def _first_per_session(d, cond_long, cond_short, window):
    """First breakout per session inside `window` (bool array)."""
    out, done = [], set()
    for i in np.flatnonzero((cond_long | cond_short) & window):
        s = d.session[i]
        if s in done:
            continue
        done.add(s)
        out.append((i, 1 if cond_long[i] else -1))
    return out


def s_ema_cross(d):
    f, s, c, a = d.ema9.to_numpy(), d.ema21.to_numpy(), d.close.to_numpy(), d.atr.to_numpy()
    up = (f > s) & (np.roll(f, 1) <= np.roll(s, 1))
    dn = (f < s) & (np.roll(f, 1) >= np.roll(s, 1))
    return [(i, 1, c[i] - 1.5 * a[i], "rr", 2.0) for i in np.flatnonzero(up)] + \
           [(i, -1, c[i] + 1.5 * a[i], "rr", 2.0) for i in np.flatnonzero(dn)]


def s_macd_ema200(d):
    m, sg, c, e200 = d.macd.to_numpy(), d.macd_sig.to_numpy(), d.close.to_numpy(), d.ema200.to_numpy()
    lo10 = d.low.rolling(10).min().to_numpy()
    hi10 = d.high.rolling(10).max().to_numpy()
    a = d.atr.to_numpy()
    up = (m > sg) & (np.roll(m, 1) <= np.roll(sg, 1)) & (m < 0) & (c > e200)
    dn = (m < sg) & (np.roll(m, 1) >= np.roll(sg, 1)) & (m > 0) & (c < e200)
    return [(i, 1, min(lo10[i], c[i] - 0.5 * a[i]), "rr", 1.5) for i in np.flatnonzero(up)] + \
           [(i, -1, max(hi10[i], c[i] + 0.5 * a[i]), "rr", 1.5) for i in np.flatnonzero(dn)]


def s_rsi_reversal(d):
    r, a = d.rsi.to_numpy(), d.atr.to_numpy()
    lo5, hi5 = d.low.rolling(5).min().to_numpy(), d.high.rolling(5).max().to_numpy()
    up = (r > 30) & (np.roll(r, 1) <= 30)
    dn = (r < 70) & (np.roll(r, 1) >= 70)
    return [(i, 1, lo5[i] - 0.25 * a[i], "rr", 1.5) for i in np.flatnonzero(up)] + \
           [(i, -1, hi5[i] + 0.25 * a[i], "rr", 1.5) for i in np.flatnonzero(dn)]


def s_bb_fade(d):
    c, lo, up_, mid, a = (d[k].to_numpy() for k in ["close", "bb_lo", "bb_up", "bb_mid", "atr"])
    lo3, hi3 = d.low.rolling(3).min().to_numpy(), d.high.rolling(3).max().to_numpy()
    longs = (np.roll(c, 1) < np.roll(lo, 1)) & (c > lo)
    shorts = (np.roll(c, 1) > np.roll(up_, 1)) & (c < up_)
    return [(i, 1, lo3[i] - 0.25 * a[i], "px", mid[i]) for i in np.flatnonzero(longs)] + \
           [(i, -1, hi3[i] + 0.25 * a[i], "px", mid[i]) for i in np.flatnonzero(shorts)]


def s_donchian(d):
    c, hi, lo, a = d.close.to_numpy(), d.dc_hi.to_numpy(), d.dc_lo.to_numpy(), d.atr.to_numpy()
    return [(i, 1, c[i] - 1.5 * a[i], "rr", 2.0) for i in np.flatnonzero(c > hi)] + \
           [(i, -1, c[i] + 1.5 * a[i], "rr", 2.0) for i in np.flatnonzero(c < lo)]


def s_vwap_bounce(d):
    c, o, l, h, vw, e20, e50, a = (d[k].to_numpy() for k in ["close", "open", "low", "high", "vwap", "ema20", "ema50", "atr"])
    # at least an hour into the session so VWAP means something
    first = d.groupby("session").cumcount().to_numpy() >= 4
    longs = first & (e20 > e50) & (l <= vw) & (c > vw) & (c > o)
    shorts = first & (e20 < e50) & (h >= vw) & (c < vw) & (c < o)
    return [(i, 1, min(l[i] - 0.25 * a[i], c[i] - 0.5 * a[i]), "rr", 2.0) for i in np.flatnonzero(longs)] + \
           [(i, -1, max(h[i] + 0.25 * a[i], c[i] + 0.5 * a[i]), "rr", 2.0) for i in np.flatnonzero(shorts)]


def _range_breakout(d, in_range, window):
    hi = d.high.where(in_range).groupby(d.session).transform("max").to_numpy()
    lo = d.low.where(in_range).groupby(d.session).transform("min").to_numpy()
    # the range is only complete once its last bar has closed
    range_done = (~in_range) & (pd.Series(in_range.astype(int)).groupby(d.session).cumsum().to_numpy() > 0)
    c = d.close.to_numpy()
    w = window & range_done & ~np.isnan(hi)
    sigs = _first_per_session(d, c > hi, c < lo, w)
    mid = (hi + lo) / 2
    return [(i, s, mid[i], "rr", 2.0) for i, s in sigs]


def s_orb_london(d):
    m = d.ldn_min.to_numpy()
    return _range_breakout(d, (m >= 8 * 60) & (m < 9 * 60), (m >= 9 * 60) & (m < 12 * 60))


def s_orb_ny(d):
    m = d.ny_min.to_numpy()
    return _range_breakout(d, (m >= 9 * 60 + 30) & (m < 10 * 60), (m >= 10 * 60) & (m < 12 * 60))


def s_asia_breakout(d):
    lm = d.ldn_min.to_numpy()
    if d.attrs["kind"] == "gold":
        nm = d.ny_min.to_numpy()
        asia = (nm >= 18 * 60) | (lm < 8 * 60)           # session open (18:00 NY) until London opens
    else:
        asia = lm < 8 * 60
        asia &= d.utc_min.to_numpy() < 8 * 60
    return _range_breakout(d, asia, (lm >= 8 * 60) & (lm < 12 * 60))


def s_pdh_pdl_sweep(d):
    h, l, c, pdh, pdl, a = (d[k].to_numpy() for k in ["high", "low", "close", "pdh", "pdl", "atr"])
    short = (h > pdh) & (c < pdh)
    long_ = (l < pdl) & (c > pdl)
    out, seen = [], set()
    for i in np.flatnonzero(short | long_):
        side = -1 if short[i] else 1
        key = (d.session[i], side)
        if key in seen:
            continue
        seen.add(key)
        out.append((i, side, h[i] + 0.25 * a[i], "rr", 2.0) if side < 0 else (i, side, l[i] - 0.25 * a[i], "rr", 2.0))
    return out


def s_aligned_pullback(d):
    """My candidate, fixed BEFORE looking at 2025-26: trade only with the 4h AND 1h trend, during London/NY,
    on a pullback to the 20 EMA that is rejected (candle closes back in the trend direction, on the right side
    of VWAP), and only when volatility is normal (not dead, not chaotic)."""
    c, o, l, h, e20, e50, vw, a, ar = (d[k].to_numpy() for k in ["close", "open", "low", "high", "ema20", "ema50", "vwap", "atr", "atr_ratio"])
    h1, h4 = d.h1.to_numpy(), d.h4.to_numpy()
    lm, nm = d.ldn_min.to_numpy(), d.ny_min.to_numpy()
    active = (lm >= 8 * 60) & (nm < 12 * 60)
    normal_vol = (ar >= 0.7) & (ar <= 2.0)
    longs = active & normal_vol & (h4 > 0) & (h1 > 0) & (e20 > e50) & (l <= e20) & (c > e20) & (c > o) & (c > vw)
    shorts = active & normal_vol & (h4 < 0) & (h1 < 0) & (e20 < e50) & (h >= e20) & (c < e20) & (c < o) & (c < vw)
    lo3 = d.low.rolling(3).min().to_numpy()
    hi3 = d.high.rolling(3).max().to_numpy()
    return [(i, 1, min(lo3[i] - 0.2 * a[i], c[i] - 0.6 * a[i]), "rr", 2.0) for i in np.flatnonzero(longs)] + \
           [(i, -1, max(hi3[i] + 0.2 * a[i], c[i] + 0.6 * a[i]), "rr", 2.0) for i in np.flatnonzero(shorts)]


def s_random(d, seed=0, p=0.01):
    """Coin flip: random bars, random direction, 1.5 ATR stop, 2R target. The 'gambling' baseline."""
    rng = random.Random(seed)
    c, a = d.close.to_numpy(), d.atr.to_numpy()
    out = []
    for i in range(len(d)):
        if rng.random() < p:
            side = 1 if rng.random() < 0.5 else -1
            out.append((i, side, c[i] - side * 1.5 * a[i], "rr", 2.0))
    return out


STRATEGIES = {
    "EMA 9/21 crossover": s_ema_cross,
    "MACD + 200 EMA": s_macd_ema200,
    "RSI 30/70 reversal": s_rsi_reversal,
    "Bollinger band fade": s_bb_fade,
    "Donchian 20 breakout": s_donchian,
    "VWAP bounce": s_vwap_bounce,
    "London opening range breakout": s_orb_london,
    "New York opening range breakout": s_orb_ny,
    "Asian range breakout": s_asia_breakout,
    "Prev-day high/low sweep": s_pdh_pdl_sweep,
    "MINE: trend-aligned pullback": s_aligned_pullback,
}


# ----------------------------------------------------------------------------- engine

def simulate(d, m: Market, sigs, name):
    o, h, l, c, a = (d[k].to_numpy() for k in ["open", "high", "low", "close", "atr"])
    end, can = d.session_end.to_numpy(), d.can_enter.to_numpy()
    n = len(d)
    trades, busy = [], -1
    warm = 300
    for i, side, sl, kind, val in sorted(sigs, key=lambda x: x[0]):
        if i < warm or i <= busy or i + 1 >= n or not can[i] or end[i] or not np.isfinite(sl) or not np.isfinite(a[i]):
            continue
        if d.session[i + 1] != d.session[i]:
            continue
        e = o[i + 1]
        risk = (e - sl) * side
        if risk < 0.25 * a[i]:                               # price already at/through the stop, or a silly tiny stop
            continue
        tp = e + side * val * risk if kind == "rr" else val
        if not np.isfinite(tp) or (tp - e) * side < 0.25 * a[i]:
            continue
        exit_px, why, j = None, "time", i + 1
        for j in range(i + 1, min(n, i + 1 + MAX_BARS)):
            if (l[j] <= sl) if side > 0 else (h[j] >= sl):
                exit_px, why = sl, "stop"
                break
            if (h[j] >= tp) if side > 0 else (l[j] <= tp):
                exit_px, why = tp, "target"
                break
            if end[j] or j == n - 1 or d.session[j + 1] != d.session[j]:
                exit_px, why = c[j], "session end"
                break
        if exit_px is None:
            exit_px = c[j]
        cost = m.cost_abs if m.cost_abs else e * m.cost_bps / 1e4
        gross = (exit_px - e) * side / risk
        trades.append({
            "strategy": name, "i": int(i), "time": d.dt[i].isoformat(), "side": side, "r": gross - cost / risk,
            "r_gross": gross, "why": why, "bars": j - i, "oos": bool(d.oos[i]), "year": d.dt[i].year,
            # what a trader could see at the moment of entry
            "htf": "with 1h+4h trend" if (d.h1[i] == side and d.h4[i] == side) else
                   ("against 1h+4h trend" if (d.h1[i] == -side and d.h4[i] == -side) else "trends mixed/flat"),
            "vwap": "right side of VWAP" if (c[i] - d.vwap[i]) * side > 0 else "wrong side of VWAP",
            "vol": "quiet (<0.7x normal)" if d.atr_ratio[i] < 0.7 else ("wild (>1.5x normal)" if d.atr_ratio[i] > 1.5 else "normal volatility"),
            "sess": session_name(d.ldn_min[i], d.ny_min[i]),
            "cost_r": cost / risk,
        })
        busy = j
    return trades


def session_name(lm, nm):
    if 9 * 60 + 30 <= nm < 12 * 60:
        return "NY morning (London/NY overlap)"
    if 8 * 60 <= lm < 12 * 60 and nm < 9 * 60 + 30:
        return "London morning"
    if 12 * 60 <= nm < 16 * 60 + 30:
        return "NY afternoon"
    return "Asia / off-hours"


def stats(tr):
    if not tr:
        return {"n": 0, "win": 0, "avg_r": 0, "avg_r_gross": 0, "pf": 0, "total_r": 0, "max_dd": 0, "t": 0, "cost_r": 0}
    r = np.array([t["r"] for t in tr])
    eq = np.cumsum(r)
    dd = float(np.max(np.maximum.accumulate(np.concatenate([[0], eq]))[1:] - eq)) if len(eq) else 0
    pos, neg = r[r > 0].sum(), -r[r < 0].sum()
    sd = r.std(ddof=1) if len(r) > 1 else 0
    return {"n": len(r), "win": float((r > 0).mean()), "avg_r": float(r.mean()),
            "avg_r_gross": float(np.mean([t["r_gross"] for t in tr])), "pf": float(pos / neg) if neg else float("inf"),
            "total_r": float(r.sum()), "max_dd": dd, "t": float(r.mean() / (sd / math.sqrt(len(r)))) if sd else 0,
            "cost_r": float(np.mean([t["cost_r"] for t in tr]))}


def verdict(s_all, s_is, s_oos, years):
    pos_years = sum(1 for v in years.values() if v["avg_r"] > 0)
    if s_all["n"] < 100:
        return "too few trades"
    if s_is["avg_r"] > 0.05 and s_oos["avg_r"] > 0.05 and s_all["t"] > 2 and pos_years >= len(years) - 1:
        return "EDGE (worth paper-trading)"
    if s_is["avg_r"] > 0 and s_oos["avg_r"] > 0:
        return "weak / maybe"
    return "no edge"


def run_market(d, m: Market):
    d.attrs["kind"] = m.kind
    rows, all_trades = [], []
    for name, fn in STRATEGIES.items():
        tr = simulate(d, m, fn(d), name)
        all_trades += tr
        rows.append(summarize(name, tr))
    rnd = []
    for seed in range(20):
        rnd += simulate(d, m, s_random(d, seed), "Random coin-flip (20 runs)")
    rows.append(summarize("Random coin-flip (20 runs)", rnd))
    return rows, all_trades, rnd


def summarize(name, tr):
    years = {}
    for y in sorted({t["year"] for t in tr}):
        years[y] = stats([t for t in tr if t["year"] == y])
    s_all, s_is, s_oos = stats(tr), stats([t for t in tr if not t["oos"]]), stats([t for t in tr if t["oos"]])
    return {"strategy": name, "all": s_all, "in_sample": s_is, "out_of_sample": s_oos,
            "years": {str(k): round(v["avg_r"], 3) for k, v in years.items()}, "verdict": verdict(s_all, s_is, s_oos, years)}


def condition_table(trades, key):
    out = {}
    for lvl in sorted({t[key] for t in trades}):
        sub = [t for t in trades if t[key] == lvl]
        s, so = stats(sub), stats([t for t in sub if t["oos"]])
        out[lvl] = {"n": s["n"], "avg_r": s["avg_r"], "win": s["win"], "oos_avg_r": so["avg_r"], "share": len(sub) / len(trades)}
    return out


# ----------------------------------------------------------------------------- report

def fmt_table(rows):
    head = "| Strategy | Trades | Win % | Avg R (after costs) | Avg R before costs | 2022-24 | 2025-26 (unseen) | Worst drawdown | By year | Verdict |\n|---|---:|---:|---:|---:|---:|---:|---:|---|---|\n"
    body = ""
    for r in rows:
        a, i, o = r["all"], r["in_sample"], r["out_of_sample"]
        yrs = " ".join(f"{k[2:]}:{v:+.2f}" for k, v in r["years"].items())
        body += (f"| {r['strategy']} | {a['n']} | {a['win'] * 100:.0f}% | **{a['avg_r']:+.3f}** | {a['avg_r_gross']:+.3f} | {i['avg_r']:+.3f} | "
                 f"{o['avg_r']:+.3f} | {a['max_dd']:.0f}R | {yrs} | {r['verdict']} |\n")
    return head + body


def fmt_conditions(tabs):
    s = ""
    for title, t in tabs.items():
        s += f"\n**{title}**\n\n| Condition at entry | Trades | Share | Win % | Avg R | Avg R 2025-26 |\n|---|---:|---:|---:|---:|---:|\n"
        for lvl, v in sorted(t.items(), key=lambda kv: -kv[1]["avg_r"]):
            s += f"| {lvl} | {v['n']} | {v['share'] * 100:.0f}% | {v['win'] * 100:.0f}% | {v['avg_r']:+.3f} | {v['oos_avg_r']:+.3f} |\n"
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/research")
    ap.add_argument("--mt5", help="MT5 cache file, e.g. data/history/XAUUSDm_M15.json")
    ap.add_argument("--market", choices=["gold", "crypto"], default="gold")
    ap.add_argument("--cost", type=float, default=0.30, help="round-trip cost in price units for --mt5 (gold $0.30)")
    ap.add_argument("--out", default="research/results")
    a = ap.parse_args()
    if a.mt5:
        jobs = [(Market(os.path.basename(a.mt5), a.market, cost_abs=a.cost), load_mt5_json(a.mt5))]
    else:
        jobs = [(Market("Gold (PAXG/USDT as XAUUSD proxy)", "gold", cost_bps=1.0), load_csv(os.path.join(a.data, "PAXGUSDT_15m.csv"))),
                (Market("Bitcoin (BTC/USDT)", "crypto", cost_bps=2.0), load_csv(os.path.join(a.data, "BTCUSDT_15m.csv")))]
    os.makedirs(a.out, exist_ok=True)
    md = "# Strategy lab results\n\n_Generated by `research/strategy_lab.py`. See `research/README.md` for the plain-English summary._\n"
    summary = {}
    for m, raw in jobs:
        d = prepare(raw, m)
        print(f"\n=== {m.name}: {len(d)} bars {d.dt.iloc[0]:%Y-%m-%d} -> {d.dt.iloc[-1]:%Y-%m-%d}", flush=True)
        rows, trades, rnd = run_market(d, m)
        for r in rows:
            a_, i_, o_ = r["all"], r["in_sample"], r["out_of_sample"]
            print(f"  {r['strategy']:<34} n={a_['n']:>5} win={a_['win'] * 100:>3.0f}% avgR={a_['avg_r']:+.3f} (gross {a_['avg_r_gross']:+.3f}) "
                  f"IS={i_['avg_r']:+.3f} OOS={o_['avg_r']:+.3f} t={a_['t']:+.1f} DD={a_['max_dd']:.0f}R  {r['verdict']}")
        tabs = {
            "Was the trade with the 1-hour and 4-hour trend?": condition_table(trades, "htf"),
            "Which side of VWAP was price on?": condition_table(trades, "vwap"),
            "How volatile was the market?": condition_table(trades, "vol"),
            "What time of day was it?": condition_table(trades, "sess"),
        }
        rtabs = {"Random entries - with/against the trend": condition_table(rnd, "htf"),
                 "Random entries - time of day": condition_table(rnd, "sess")}
        summary[m.name] = {"strategies": rows, "conditions": tabs, "random_conditions": rtabs,
                           "from": str(d.dt.iloc[0]), "to": str(d.dt.iloc[-1]),
                           "cost": m.cost_abs or f"{m.cost_bps} bps"}
        md += f"\n## {m.name}\n\n{d.dt.iloc[0]:%Y-%m-%d} to {d.dt.iloc[-1]:%Y-%m-%d}, 15-minute candles, round-trip cost {summary[m.name]['cost']}.\n\n"
        md += fmt_table(rows)
        md += "\n### What conditions at entry helped? (all strategy trades pooled, random excluded)\n" + fmt_conditions(tabs)
        md += "\n### Same check on random coin-flip entries (does the condition help on its own?)\n" + fmt_conditions(rtabs)
        safe = "".join(ch for ch in m.name if ch.isalnum())[:20]
        pd.DataFrame(trades).to_csv(os.path.join(a.out, f"trades_{safe}.csv"), index=False)
    with open(os.path.join(a.out, "RESULTS.md"), "w") as f:
        f.write(md)
    with open(os.path.join(a.out, "summary.json"), "w") as f:
        json.dump(summary, f, indent=1, default=str)
    print(f"\nwrote {a.out}/RESULTS.md")


if __name__ == "__main__":
    main()
