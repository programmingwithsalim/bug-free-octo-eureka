# Strategy lab: what actually works for day trading gold and Bitcoin?

Plain-English summary of the backtest in `research/strategy_lab.py`.
Full tables: [`results/RESULTS.md`](results/RESULTS.md).

## What was tested

- **Markets:** Gold and Bitcoin, 15-minute candles, **Jan 2022 to Dec 2026** (about 5 years).
  - Gold used PAXG, a token that tracks the gold price, because free XAUUSD data couldn't be downloaded here.
  - You can re-run everything on your own Exness data (see the end of this file).
- **Strategies:**
  - 10 of the most popular ones: EMA 9/21 crossover, MACD + 200 EMA, RSI 30/70 reversal, Bollinger band fade, Donchian breakout, VWAP bounce, London and New York opening range breakouts, Asian range breakout, and the previous-day high/low "liquidity sweep".
  - 1 of my own: a **trend-aligned pullback**. It trades only when the 1-hour and 4-hour trends agree, waits for a pullback to the 20 EMA, and requires the London or New York session and normal volatility.
  - A **random coin flip** with the same stops and targets. This is the "gambling" baseline: a strategy that can't beat it is worthless.
- **Rules applied to every strategy:**
  - The trade enters at the next candle's open, after the signal candle has closed.
  - Spreads and costs are paid on every trade.
  - If a candle touches both the stop and the target, the stop is counted first.
  - Every trade is closed the same day, within 8 hours at most.
  - Gold is not traded on weekends.
- **Fair test:** every strategy was designed and fixed before running it. **2025–2026 was kept as "unseen" data** that nothing was tuned on.

Results are in **R**: +1R means you won what you risked, and −1R means you lost what you risked. "Avg R" is what you make per trade on average. Above 0 means the strategy makes money.

## The results, honestly

| Strategy | Gold avg R | Bitcoin avg R |
|---|---:|---:|
| EMA 9/21 crossover | −0.17 | −0.03 |
| MACD + 200 EMA | −0.12 | −0.05 |
| RSI 30/70 reversal | −0.05 | −0.07 |
| Bollinger band fade | −0.04 | −0.10 |
| Donchian breakout | −0.10 | −0.07 |
| VWAP bounce | −0.12 | −0.06 |
| London opening range breakout | −0.18 | −0.09 |
| New York opening range breakout | −0.07 | +0.03 (positive in 2022–24, flat in 2025–26) |
| Asian range breakout | 0.00 | −0.05 |
| Previous-day high/low sweep | −0.05 | −0.05 |
| **Mine: trend-aligned pullback** | +0.01 (−0.12 in 2022–24, +0.20 in 2025–26) | +0.03 (+0.08, then −0.03) |
| *Random coin flip* | *−0.08* | *−0.06* |

**None of the popular strategies has a real edge on its own after costs.** Most of them did about the same as, or worse than, flipping a coin. My own strategy was the best of the group, but its results flip between good and bad years, so it isn't proven either.

That's not a failure of the test. It's the most useful thing it can tell you: **the indicator or pattern is not where the money comes from.** If it were that simple, everyone watching the same YouTube strategy would be rich.

## What the data says helps (and hurts)

These conditions were checked across more than 110,000 test trades, including the random ones:

1. **Trade with the bigger trend.** This was the most consistent finding, in both gold and Bitcoin, in both periods, and even for random entries.
   - Trades in the same direction as **both the 1-hour and 4-hour trend** lost much less than trades against it (gold: −0.06 vs −0.12R; Bitcoin: −0.04 vs −0.07R).
   - Random entries taken with the trend were close to break-even. Random entries against the trend lost clearly.
   - On its own this is not enough to make money, but trading against the trend is a reliable way to lose.
2. **Skip quiet, dead markets.** When volatility was below normal, every strategy did worst, in both markets: −0.12 to −0.13R per trade. Moves are too small to beat the spread.
3. **In Bitcoin, be on the right side of VWAP.** Longs above VWAP and shorts below it did much better (−0.04 vs −0.10R). In gold the effect was mixed.
4. **Be careful with the London open breakout in gold.** The London morning was the worst time of day for gold trades, because lots of early breakouts fail.
5. **Costs are a hidden killer.** The spread alone took **0.03 to 0.08R from every trade**. That turned several "almost break-even" strategies into losers. Tight stops and frequent trading make it worse.

## Your checklist before entering a trade

Answer every question. **One "no" means no trade.**

**The market**
1. **Is the trend clear and in my direction?** On the 1-hour and the 4-hour chart, price should be above a rising 50 EMA for a long, or below a falling one for a short. If the trends disagree, I wait.
2. **Is the market actually moving?** If candles are tiny compared with the last few days, I sit out.
3. **Is it a good time?** I trade the London or New York session. I avoid the 15 minutes before and after big news (CPI, NFP, FOMC).
4. **Is price on the right side of VWAP?** For a long it should be above, for a short below. This matters most for Bitcoin.

**The trade**

5. **Is this my written setup, exactly?** If I'm only "kind of" seeing it, I don't take it.
6. **Where is my stop, and does it sit somewhere logical?** It should go beyond the swing or the pullback, not at a random dollar amount.
7. **Is the target at least 1.5–2 times the stop, with no big level blocking the way?** Watch for the previous day's high or low, or a round number.
8. **Is the spread small next to my stop?** If the spread is more than about 5% of the stop distance, the trade starts too far behind.

**Me**

9. **Is my position size set so this trade risks at most 0.5–1% of my account?**
10. **Am I under my daily loss limit, and have I had fewer than 3 losses today?**
11. **Am I calm?** If I'm bored, angry, or trying to win back a loss, I close the chart.

## What I'd actually do next

1. **Don't trust any strategy yet, mine included.** This backtest found no proven edge, and that is the honest answer.
2. **Use the checklist as a filter, not as a strategy.** It mostly stops you from taking the worst trades, which is where most money is lost.
3. **Paper-trade one simple setup for 30 days.** The trend-aligned pullback is a reasonable choice because it follows the checklist. Log every trade in the Trade Journal app.
4. **Only go live, at small size, if the paper results are positive after 50+ trades and you broke no rules.** If they're not positive, the most profitable decision is not to day trade and to put the money in a long-term index investment instead. That is the real way to stop gambling.

## Re-running it yourself

```bash
python research/fetch_binance.py                # download/refresh BTC and gold (PAXG) data
python research/strategy_lab.py                 # run all strategies, writes research/results/
# on your own Exness gold history cached by the app (data/history/XAUUSDm_M15.json):
python research/strategy_lab.py --mt5 data/history/XAUUSDm_M15.json --market gold --cost 0.30
```

This is a decision aid, not financial advice. Past results don't guarantee anything, and a backtest flatters a strategy compared with live trading.
