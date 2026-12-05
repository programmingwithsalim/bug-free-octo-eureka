"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { CandlestickSeries, ColorType, LineSeries, LineStyle, createChart, createSeriesMarkers, type SeriesMarker, type UTCTimestamp } from "lightweight-charts";
import { RefreshCw } from "lucide-react";
import type { IndSignal, IndView } from "@/lib/indicator";
import { localOffsetSec } from "@/lib/chart";
import { SYMBOL_LABELS, symbolLabel } from "@/lib/alerts";

const css = (n: string) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const px = (n: number) => n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const when = (t: number) => new Date(t * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
const OUT: Record<string, string> = { open: "Open", tp: "Target hit", sl: "Stopped", time: "Timed out", skipped: "Skipped" };

function Chart({ v, theme }: { v: IndView; theme: string }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!box.current) return;
    const up = css("--green"), down = css("--red"), accent = css("--accent"), muted = css("--muted"), amber = css("--amber");
    const chart = createChart(box.current, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: muted, fontFamily: "inherit", attributionLogo: false },
      grid: { vertLines: { visible: false }, horzLines: { color: css("--line"), style: LineStyle.Dotted } },
      rightPriceScale: { borderVisible: false }, timeScale: { borderVisible: false, timeVisible: true },
    });
    const off = localOffsetSec(v.to * 1000);
    const T = (t: number) => (t + off) as UTCTimestamp;
    const series = chart.addSeries(CandlestickSeries, { upColor: up, downColor: down, borderVisible: false, wickUpColor: up, wickDownColor: down, priceLineVisible: false, lastValueVisible: false });
    series.setData(v.candles.map(([t, o, h, l, c]) => ({ time: T(t), open: o, high: h, low: l, close: c })));

    // signals: green triangle below the bar for longs, red above for shorts
    const marks: SeriesMarker<UTCTimestamp>[] = v.signals.map((s) => ({
      time: T(s.time), position: (s.side === "buy" ? "belowBar" : "aboveBar") as "belowBar" | "aboveBar", shape: (s.side === "buy" ? "arrowUp" : "arrowDown") as "arrowUp" | "arrowDown",
      color: s.side === "buy" ? up : down, text: s.trigger.replace("Liquidity sweep & reclaim", "Sweep").replace("Engulfing candle", "Engulf"),
    }));
    createSeriesMarkers(series, marks.sort((a, b) => (a.time as number) - (b.time as number)));

    // BOS / CHoCH drawn on the broken level, from the swing that made it to the candle that broke it
    const seg = (a0: number, b: number, price: number, color: string, label: string, style: LineStyle, below: boolean) => {
      const a = Math.max(a0, v.from);                       // a swing that formed before the window must not stretch the time axis
      if (b <= a) return;
      const ls = chart.addSeries(LineSeries, { color, lineWidth: 1, lineStyle: style, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
      ls.setData([{ time: T(a), value: price }, { time: T(b), value: price }]);
      createSeriesMarkers(ls, [{ time: T(b), position: below ? "belowBar" : "aboveBar", shape: "circle", color, text: label, size: 0 } as SeriesMarker<UTCTimestamp>]);
    };
    for (const e of v.events) seg(e.level_t, e.t, e.level, e.kind === "CHoCH" ? amber : accent, e.kind, e.kind === "CHoCH" ? LineStyle.Dashed : LineStyle.Dotted, e.dir === "down");

    // entry / stop / target of each tracked trade
    for (const s of v.signals.slice(-14)) {
      const end = s.end ?? v.to;
      seg(s.time, end, s.entry, accent, "", LineStyle.Dotted, false);
      seg(s.time, end, s.sl, down, "", LineStyle.Dashed, false);
      seg(s.time, end, s.tp, up, "", LineStyle.Dashed, false);
    }
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [v, theme]);
  return <div ref={box} className="tc-box fade-in" style={{ height: 460 }} />;
}

export default function IndicatorPanel({ theme }: { theme: string }) {
  const [v, setV] = useState<IndView | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [bars, setBars] = useState(400);
  const [busy, setBusy] = useState(false);
  const [symbol, setSymbol] = useState("XAUUSDm");

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const r = await fetch(`/api/indicator?bars=${bars}&symbol=${encodeURIComponent(symbol)}`);
      const d = await r.json();
      if (!r.ok || !d.ok) throw new Error(d.error ?? "Could not load the indicator");
      setV(d); setErr(null);
    } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  }, [bars, symbol]);
  useEffect(() => { setV(null); }, [symbol]);          // never show one market's chart under another market's name
  useEffect(() => { load(); const id = setInterval(load, 60_000); return () => clearInterval(id); }, [load]);

  const last: IndSignal | undefined = v?.signals[v.signals.length - 1];
  const ev = v?.evidence;
  return (
    <div className="grid">
      <div className="page-head">
        <div><h2>Price action indicator</h2><div className="sub">Structure trend, pullback to the right half of the range, sweep / engulfing / pin-bar trigger. One trade tracked at a time.</div></div>
        <div className="bar" style={{ margin: 0 }}>
          {Object.entries(SYMBOL_LABELS).map(([s, name]) => <button key={s} className={`btn ${s === symbol ? "" : "ghost"}`} aria-pressed={s === symbol} onClick={() => setSymbol(s)}>{name}</button>)}
          <select className="sel" value={bars} onChange={(e) => setBars(Number(e.target.value))} aria-label="Bars">{[200, 400, 800, 1500].map((b) => <option key={b} value={b}>Last {b} candles (M15)</option>)}</select>
          <button className="btn ghost" onClick={load} disabled={busy}><RefreshCw size={15} className={busy ? "spin" : ""} />Refresh</button>
        </div>
      </div>
      {err && <div className="note neg">{err}</div>}

      <div className="note">
        <b>How it works.</b> <b>Trend:</b> read from market structure; a close beyond the last swing high/low is drawn as a <b>BOS</b> (continuation, blue) or a <b>CHoCH</b> (reversal, amber) on the broken level. <b>Pullback:</b> longs only in the lower half of the recent range, shorts only in the upper half. <b>Trigger:</b> a liquidity sweep and reclaim, an engulfing candle or a pin bar, in the direction of the trend. <b>Signal:</b> a green triangle below the bar (long) or a red one above (short), with the stop beyond the trigger candle and the target at 2R; entry/stop/target lines stay on the chart until the trade ends.
      </div>
      {ev?.raw && (
        <div className={`note ${ev.raw.avg_r < 0.1 ? "neg" : ""}`}>
          <b>Honest scoreboard</b> (13 months of {symbolLabel(symbol)} M15, spread paid, entry at the next candle's open): as charted, this indicator made <b>{ev.raw.avg_r >= 0 ? "+" : ""}{ev.raw.avg_r.toFixed(2)}R per trade</b> over {ev.raw.n} trades ({Math.round(ev.raw.win * 100)}% win, profit factor {ev.raw.pf.toFixed(2)}), {ev.raw.oos_avg_r >= 0 ? "+" : ""}{ev.raw.oos_avg_r.toFixed(2)}R on the held-out last 30%. {ev.raw.passes ? "It passed the quality gate." : "It did NOT pass the quality gate, so alerts for it stay off unless you switch them on. Treat the signals as a structured prompt to look, not an edge."}{ev.filtered ? ` With the H4/H1 bias filter added it scored ${ev.filtered.avg_r >= 0 ? "+" : ""}${ev.filtered.avg_r.toFixed(2)}R (${ev.filtered.n} trades).` : ""}
        </div>
      )}

      <div className="grid kpis k4 anim">
        <div className="card kpi" style={{ "--d": 0 } as React.CSSProperties}><div className="l">Structure trend</div><div className={`v ${v?.trend === "up" ? "pos" : v?.trend === "down" ? "neg" : ""}`}>{v ? v.trend.toUpperCase() : "…"}</div><div className="s">from the last BOS / CHoCH</div></div>
        <div className="card kpi" style={{ "--d": 1 } as React.CSSProperties}><div className="l">H4 + H1 bias</div><div className="v">{v ? v.snapshot.bias : "…"}</div><div className="s">{v?.snapshot.regime} · {v?.snapshot.mode} mode</div></div>
        <div className="card kpi" style={{ "--d": 2 } as React.CSSProperties}><div className="l">Tracked in this window</div><div className="v">{v ? `${v.summary.wins}/${v.summary.n}` : "…"}</div><div className="s">{v ? `${v.summary.sum_r >= 0 ? "+" : ""}${v.summary.sum_r}R · ${v.summary.open} open` : ""}</div></div>
        <div className="card kpi" style={{ "--d": 3 } as React.CSSProperties}><div className="l">Latest signal</div><div className={`v ${last?.side === "buy" ? "pos" : last?.side === "sell" ? "neg" : ""}`}>{last ? (last.side === "buy" ? "LONG" : "SHORT") : "none"}</div><div className="s">{last ? `${when(last.close_time)} · ${OUT[last.status]}` : "in this window"}</div></div>
      </div>

      <div className="card">{!v ? <div className="skel" style={{ height: 460 }} /> : <Chart v={v} theme={theme} />}</div>

      <div className="card">
        <h3>Signals in this window</h3>
        {!v?.signals.length ? <div className="muted">No signal in the last {bars} candles.</div> : (
          <div className="scroll"><table className="tight">
            <thead><tr><th>Closed</th><th>Side</th><th>Trigger</th><th>Entry</th><th>Stop</th><th>Target</th><th>H4/H1</th><th>Result</th></tr></thead>
            <tbody>{[...v.signals].reverse().map((s) => (
              <tr key={s.time}>
                <td>{when(s.close_time)}</td><td><span className={`side-pill ${s.side === "buy" ? "long" : "short"}`}>{s.side === "buy" ? "LONG" : "SHORT"}</span></td>
                <td>{s.trigger}{s.swept ? " ⚑" : ""}<div className="muted" style={{ fontSize: 12 }}>{s.reasons[0]}</div></td>
                <td>{px(s.entry)}</td><td className="neg">{px(s.sl)}</td><td className="pos">{px(s.tp)}</td>
                <td>{s.agrees ? "agrees" : <span className="muted">against / neutral</span>}</td>
                <td className={s.r == null ? "" : s.r > 0 ? "pos" : "neg"}>{OUT[s.status]}{s.r != null && s.status !== "open" && s.status !== "skipped" ? ` ${s.r >= 0 ? "+" : ""}${s.r.toFixed(2)}R` : ""}</td>
              </tr>))}</tbody>
          </table></div>
        )}
        <p className="hint">Decision aid, not advice. Results are tracked with the same rules as the backtest: entry at the next candle's open, stop wins ties, trade closed after 24h if neither is hit.</p>
      </div>
    </div>
  );
}
