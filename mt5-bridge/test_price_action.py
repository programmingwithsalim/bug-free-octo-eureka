import price_action as PA
from patterns import Series
from test_patterns import mirror, path


def scan(rows):
    s = Series(rows)
    return s, [(i, x) for i in range(45, s.n) for x in PA.signals(s, i)]


# Downtrend (lower highs 120 > 112 > 106, lower lows 100 > 96), a last bearish candle, a displacement candle that closes above
# the last lower high (CHoCH), a pullback that stays out of the order block, then the first return into it with a bullish close.
DOWN = [100, 120, 100, 112, 96, 106, 99]
DOWN_STEPS = [20, 20, 10, 16, 10, 9]
CHOCH = [(99.0, 99.2, 98.2, 98.5),            # last bearish candle = order block 98.2-99.2
         (98.5, 108.3, 98.4, 108.0),          # displacement: closes above the last lower high (106.2)
         (108.0, 108.4, 106.5, 106.8), (106.8, 107.0, 104.5, 104.8), (104.8, 105.0, 102.5, 102.8), (102.8, 103.0, 100.5, 100.8),
         (100.5, 101.6, 98.9, 101.2)]         # first return into the block, bullish close


def test_change_of_character_then_order_block_retest_is_a_buy_with_stop_below_the_zone():
    s, hits = scan(path(DOWN, DOWN_STEPS, extra=CHOCH))
    assert len(hits) == 1
    i, x = hits[0]
    assert i == s.n - 1 and x["setup"] == "pa_choch_zone" and x["side"] == "buy"
    assert x["sl"] < 98.2 < x["entry"] < x["tp"]                           # stop beyond the zone, entry after rejection
    assert abs((x["tp"] - x["entry"]) - 2 * (x["entry"] - x["sl"])) < 1e-9   # 2R fallback target
    assert any("Change of character" in r for r in x["reasons"]) and any("discount" in r for r in x["reasons"])
    assert not x["swept"] and x["level_label"] == "Order block"


def test_the_mirror_image_is_a_sell():
    s, hits = scan(mirror(path(DOWN, DOWN_STEPS, extra=CHOCH)))
    assert len(hits) == 1 and hits[0][1]["setup"] == "pa_choch_zone" and hits[0][1]["side"] == "sell"
    x = hits[0][1]
    assert x["sl"] > x["entry"] > x["tp"] and any("premium" in r for r in x["reasons"])


UP = [100, 110, 104, 116, 108, 124, 115]
BOS = [(115.0, 115.2, 114.2, 114.5),          # last bearish candle = order block 114.2-115.2
       (114.5, 126.0, 114.4, 125.5),          # displacement closing above the last higher high (124.2): continuation
       (125.5, 125.8, 122.0, 122.3), (122.3, 122.5, 119.0, 119.3), (119.3, 119.5, 116.5, 116.8),
       (116.2, 117.0, 114.9, 116.9)]


def test_break_of_structure_in_an_uptrend_is_labelled_a_continuation():
    s, hits = scan(path(UP, [10] * 6, extra=BOS))
    assert len(hits) == 1
    x = hits[0][1]
    assert x["setup"] == "pa_bos_zone" and x["side"] == "buy" and any("Break of structure" in r and "continuation" in r for r in x["reasons"])


def test_only_the_first_return_into_a_zone_counts():
    again = CHOCH[:-1] + [(100.8, 101.0, 98.9, 100.6), (100.6, 104.0, 100.4, 103.8), (103.8, 104.0, 101.0, 101.4), (101.4, 101.6, 98.8, 101.3)]
    s, hits = scan(path(DOWN, DOWN_STEPS, extra=again))
    # the first touch (bar -4) may signal; the second return into the SAME zone must not
    assert all(i < s.n - 1 for i, _ in hits)


def test_no_displacement_no_structure_shift():
    weak = [(99.0, 99.2, 98.2, 98.5), (98.5, 100.0, 98.4, 99.6)] + CHOCH[2:]      # the "break" candle is small and does not clear 106.2
    assert scan(path(DOWN, DOWN_STEPS, extra=weak))[1] == []


def test_a_zone_that_price_closed_through_is_dead():
    broken = CHOCH[:-1] + [(100.8, 101.0, 97.0, 97.4), (97.4, 101.7, 97.3, 101.5)]     # closes below the order block, then bounces into it
    assert [h for h in scan(path(DOWN, DOWN_STEPS, extra=broken))[1] if h[1]["side"] == "buy" and h[0] == len(path(DOWN, DOWN_STEPS, extra=broken)) - 1] == []


def test_sweep_before_the_shift_is_flagged_as_confluence_and_pushes_the_stop_beyond_the_sweep():
    # same story, but the leg into the shift first dips under the 95.8 swing low (stops taken), then reclaims
    sweep = [(99.0, 99.2, 98.2, 98.5), (98.5, 98.6, 94.8, 95.4), (95.4, 108.4, 95.3, 108.0),
             (108.0, 108.4, 106.5, 106.8), (106.8, 107.0, 104.5, 104.8), (104.8, 105.0, 102.5, 102.8), (99.4, 101.4, 98.0, 101.0)]
    s = Series(path(DOWN, DOWN_STEPS, extra=sweep))
    hits = [(i, x) for i in range(45, s.n) for x in PA.signals(s, i, extra=[])]
    swept = [x for _, x in hits if x.get("swept")]
    assert swept and swept[0]["sl"] < 94.8                                            # stop sits beyond the swept low
    assert any("swept swing low" in r for r in swept[0]["reasons"])


def test_no_lookahead_future_bars_never_change_earlier_signals():
    rows = path(DOWN, DOWN_STEPS, extra=CHOCH)
    s, hits = scan(rows)
    cut = hits[0][0]
    wild = rows[: cut + 1] + [(t, o + 40, h + 60, l - 60, c + 40) for t, o, h, l, c in path(DOWN, DOWN_STEPS, extra=CHOCH + CHOCH)[cut + 1:]]
    s2 = Series(wild)
    assert [(i, x["setup"]) for i in range(45, cut + 1) for x in PA.signals(s2, i)] == [(cut, "pa_choch_zone")]
