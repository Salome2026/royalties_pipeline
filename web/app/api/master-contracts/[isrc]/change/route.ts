import { NextRequest, NextResponse } from "next/server";
import { apiConfig, royaltyHeaders } from "../../../_auth";

type Context = { params: Promise<{ isrc: string }> };
async function forward(request: NextRequest, context: Context, method: "PUT" | "DELETE") {
  const config = await apiConfig();
  if ("error" in config) return config.error;
  const { isrc } = await context.params;
  const query = method === "DELETE" ? `?expected_version=${encodeURIComponent(request.nextUrl.searchParams.get("expected_version") || "")}` : "";
  const response = await fetch(`${config.apiUrl}/master-contracts/${encodeURIComponent(isrc)}/change${query}`, {
    method, cache: "no-store", headers: { ...royaltyHeaders(config), "Content-Type": "application/json" },
    body: method === "PUT" ? JSON.stringify(await request.json()) : undefined,
  });
  const body = await response.json().catch(() => ({}));
  return NextResponse.json(response.ok ? body : { error: body.detail || `Error API ${response.status}` }, { status: response.status });
}
export async function PUT(request: NextRequest, context: Context) { return forward(request, context, "PUT"); }
export async function DELETE(request: NextRequest, context: Context) { return forward(request, context, "DELETE"); }
