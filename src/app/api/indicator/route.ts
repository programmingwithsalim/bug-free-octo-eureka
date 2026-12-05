import { getIndicatorView, isLocalRequest } from "@/lib/server";

export const dynamic = "force-dynamic";
export const maxDuration = 120;

/** GET /api/indicator?bars=400 - the price-action indicator's chart data (read-only MT5). */
export async function GET(req: Request) {
  if (!isLocalRequest(req)) return Response.json({ error: "Local access only" }, { status: 403 });
  const bars = Math.min(1500, Math.max(100, Math.round(Number(new URL(req.url).searchParams.get("bars")) || 400)));
  try {
    const d = await getIndicatorView(bars);
    return Response.json(d, { status: d?.ok ? 200 : 502 });
  } catch (e) {
    return Response.json({ ok: false, error: (e as Error).message }, { status: 502 });
  }
}
