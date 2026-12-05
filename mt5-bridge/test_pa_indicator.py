import pa_indicator as PI
import strategies as S
from patterns import Series
from test_patterns import mirror, path

# Uptrend (higher highs 110/116/124/130, higher lows 104/108/114), then a pullback to 117 = lower half of the recent range,
# with the pullback low staying ABOVE the last swing low (113.8) so it is not a liquidity sweep.
UP = [100, 110, 104, 116, 108, 124, 114, 130, 117]
STEPS = [10] * 8
PIN = (117.0, 117.4, 115.0, 117.3)                           # long lower wick, closes at the top: a pin bar / hammer


def sigs(rows):
    s = Series(rows)
    return s, [(i, x) for i in range(45, s.n) for x in PI.signals(s, i)]


def last_signal(rows):
    s, hits = sigs(rows)
    return [x for i, x in hits if i == s.n - 1]


def test_structure_labels_bos_for_continuation_and_choch_for_reversal_on_the_broken_level():
    rows = path([100, 110, 104, 116, 108, 124, 114, 128, 118, 126, 100, 92], [10] * 11)
    s = Series(rows)
    st = PI.structure(s)
    kinds = [(e["kind"], e["dir"]) for e in st["events"]]
    assert ("BOS", "up") in kinds and ("CHoCH", "down") in kinds and st["events"][-1]["dir"] == "down"
    choch = next(e for e in st["events"] if e["kind"] == "CHoCH" and e["dir"] == "down")
    assert 117 < choch["level"] < 119                          # drawn on the broken swing low (the 118 higher low)
    assert st["trend"][-1] == -1 and any(st["trend"][i] == 1 for i in range(45, s.n))
    assert all(e["i"] > e["level_i"] for e in st["events"])    # a break always comes after the swing it breaks


def test_long_signal_needs_uptrend_lower_half_pullback_and_a_trigger_candle():
    x, = last_signal(path(UP, STEPS, extra=[PIN]))
    assert x["setup"] == "pa_pullback" and x["side"] == "buy" and x["trigger"] == "Pin bar" and x["trend"] == "up" and not x["swept"]
    assert x["sl"] < 115.0 < x["entry"] < x["tp"] and abs((x["tp"] - x["entry"]) - 2 * (x["entry"] - x["sl"])) < 1e-9
    assert any(r.startswith("Uptrend") for r in x["reasons"]) and any("lower" in r and "range" in r for r in x["reasons"])
    assert x["points"] and x["points"][0]["label"] in ("BOS", "CHoCH")        # the structure break that defines the trend


def test_the_same_candle_at_the_top_of_the_range_is_not_a_pullback():
    top = path([100, 110, 104, 116, 108, 124, 114, 130], [10] * 7, extra=[(130.0, 130.5, 128.0, 130.4)])
    assert last_signal(top) == []


def test_no_trigger_candle_no_signal():
    assert last_signal(path(UP, STEPS, extra=[(117.0, 117.3, 116.7, 117.1)])) == []


def test_engulfing_candle_is_a_trigger_and_the_stop_covers_both_candles():
    eng = [(117.0, 117.1, 115.6, 115.8), (115.7, 118.2, 115.5, 118.0)]          # bearish candle then a bullish engulfing
    x, = last_signal(path(UP, STEPS, extra=eng))
    assert x["trigger"] == "Engulfing candle" and x["sl"] < 115.5 and x["side"] == "buy"


def test_liquidity_sweep_and_reclaim_is_a_trigger_and_beats_a_plain_pin_bar():
    sweep = (117.0, 117.4, 113.0, 117.3)                                         # same pin bar, but it dips under the 113.8 swing low
    x, = last_signal(path(UP, STEPS, extra=[sweep]))
    assert x["trigger"] == "Liquidity sweep & reclaim" and x["swept"] and x["sl"] < 113.0


def test_mirror_is_a_short():
    x, = last_signal(mirror(path(UP, STEPS, extra=[PIN])))
    assert x["side"] == "sell" and x["trend"] == "down" and x["sl"] > x["entry"] > x["tp"]


def test_the_candle_that_breaks_structure_is_never_a_signal():
    assert last_signal(path(UP, STEPS, extra=[(117.0, 117.2, 102.0, 104.0)])) == []     # closes below the last swing low: a CHoCH bar


def test_one_trade_at_a_time_and_tracking_to_target():
    second = (117.3, 117.7, 115.3, 117.6)                                         # another pin bar while the first trade is still open
    drift = (117.6, 118.6, 117.5, 118.4)
    win = (118.4, 123.4, 118.3, 123.0)                                            # reaches the 2R target
    out = PI.compute(S.Context(Series(path(UP, STEPS, extra=[PIN, second, drift, win])), "M15"))
    assert len(out["signals"]) == 1 and out["active"] is None                     # the second pin bar was ignored
    sg = out["signals"][0]
    assert sg["status"] == "tp" and 1.5 < sg["r"] <= 2.6
    assert sg["tp1"] > sg["entry"] and sg["rr"] == 2.0 and sg["bias"]["agrees"] is False        # no H4/H1 data in the test: never "agrees"


def test_a_stopped_trade_frees_the_indicator_and_an_open_one_stays_active():
    stop = (117.3, 117.5, 113.0, 113.5)
    out = PI.compute(S.Context(Series(path(UP, STEPS, extra=[PIN, stop])), "M15"))
    assert out["signals"][0]["status"] == "sl" and out["signals"][0]["r"] == -1.0 and out["active"] is None
    live = PI.compute(S.Context(Series(path(UP, STEPS, extra=[PIN, (117.3, 117.9, 116.9, 117.7)])), "M15"))
    assert live["active"] is not None and live["active"]["status"] == "open" and live["signals"][0] is live["active"]


def test_view_has_everything_the_chart_draws():
    import indicator_view as IV
    rows = path(UP, STEPS, extra=[PIN, (117.3, 117.9, 116.9, 117.7), (117.7, 118.4, 117.6, 118.2), (118.2, 123.4, 118.1, 123.0)])
    v = IV.build_view(S.Context(Series(rows), "M15"), bars=len(rows))
    assert v["ok"] and v["tf"] == "M15" and len(v["candles"]) == v["bars"] and v["candles"][-1][0] == rows[-1][0]
    assert v["trend"] == "up" and {e["kind"] for e in v["events"]} <= {"BOS", "CHoCH"} and all(e["level_t"] < e["t"] for e in v["events"])
    assert len(v["signals"]) == 1 and v["signals"][0]["status"] == "tp" and v["signals"][0]["end"] > v["signals"][0]["time"]
    assert v["summary"] == {"n": 1, "wins": 1, "sum_r": v["signals"][0]["r"], "open": 0}
    assert v["signals"][0]["points"] and set(v["snapshot"]) >= {"bias", "regime", "price", "action"}
    import json
    json.dumps(v)                                                                  # must be JSON-serialisable for the API


def test_no_lookahead_future_bars_never_change_earlier_signals():
    rows = path(UP, STEPS, extra=[PIN])
    s, hits = sigs(rows)
    cut = hits[0][0]
    wild = rows[: cut + 1] + [(rows[-1][0] + 900 * (k + 1), 150.0, 190.0, 100.0, 170.0) for k in range(6)]
    s2 = Series(wild)
    assert [(i, x["trigger"]) for i in range(45, cut + 1) for x in PI.signals(s2, i)] == [(cut, "Pin bar")]
