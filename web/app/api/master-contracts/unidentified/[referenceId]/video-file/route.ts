import { NextRequest, NextResponse } from "next/server";
import { apiConfig, royaltyHeaders } from "../../../../_auth";

type Context = { params: Promise<{ referenceId: string }> };
export async function POST(request: NextRequest, context: Context) {
  if (request.headers.get("origin")) {
    const host = request.headers.get("x-forwarded-host")?.split(",")[0].trim() || request.headers.get("host") || request.nextUrl.host;
    const protocol = request.headers.get("x-forwarded-proto")?.split(",")[0].trim() || request.nextUrl.protocol.replace(":", "");
    try {
      const origin = new URL(request.headers.get("origin")!);
      if (origin.host !== host || origin.protocol !== `${protocol}:`) throw new Error("Origin mismatch");
    } catch { return NextResponse.json({ error: "Origen no permitido." }, { status: 403 }); }
  }
  const config = await apiConfig();
  if ("error" in config) return config.error;
  const { referenceId } = await context.params;
  const response = await fetch(`${config.apiUrl}/master-contract-unidentified/${encodeURIComponent(referenceId)}/video-file`, {
    method: "POST", headers: { ...royaltyHeaders(config), "Content-Type": "application/json" },
    body: JSON.stringify(await request.json()), cache: "no-store",
  });
  const body = await response.json().catch(() => ({}));
  return NextResponse.json(response.ok ? body : { error: body.detail || "No se pudo crear la ficha." }, { status: response.status });
}
