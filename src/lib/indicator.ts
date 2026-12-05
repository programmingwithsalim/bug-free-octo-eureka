/** Shapes returned by /api/indicator (mt5-bridge/indicator_view.py). */
export interface IndSignal {
  side: "buy" | "sell"; entry: number; sl: number; tp: number; tp1: number; trigger: string; trend: "up" | "down"; status: "open" | "tp" | "sl" | "time" | "skipped"; r: number | null;
  swept: boolean; level: number; level_label: string; time: number; close_time: number; end: number | null; reasons: string[]; agrees: boolean; h4: string | null; h1: string | null;
  points: { t: number; price: number; label: string }[];
}
export interface IndEvent { t: number; level: number; level_t: number; kind: "BOS" | "CHoCH"; dir: "up" | "down" }
export interface IndView {
  ok: boolean; error?: string; bars: number; from: number; to: number; tf: string; candles: [number, number, number, number, number][];
  events: IndEvent[]; signals: IndSignal[]; trend: "up" | "down" | "none";
  summary: { n: number; wins: number; sum_r: number; open: number };
  snapshot: { price: number; bias: string; strength: string; regime: string; mode: string; why: string; action: string; atr: number };
  evidence?: { raw: EvidenceRow | null; filtered: EvidenceRow | null; generated: number | null };
}
export interface EvidenceRow { n: number; win: number; avg_r: number; pf: number; oos_n: number; oos_avg_r: number; passes: boolean }
