import { NextRequest, NextResponse } from "next/server";
import { apiConfig, royaltyHeaders } from "../_auth";

export async function GET() {
  const config = await apiConfig();
  if ("error" in config) return config.error;
  const response = await fetch(`${config.apiUrl}/master-contract-templates`, {
    headers: royaltyHeaders(config), cache: "no-store",
  });
  const data = await response.json().catch(() => ({}));
  return NextResponse.json(response.ok ? data : { error: data.detail || "No se pudieron cargar los contratos." }, { status: response.status });
}

export async function PUT(request: NextRequest) {
  const config = await apiConfig();
  if ("error" in config) return config.error;
  const response = await fetch(`${config.apiUrl}/master-contract-artist-models`, {
    method: "PUT", headers: { ...royaltyHeaders(config), "Content-Type": "application/json" },
    body: await request.text(), cache: "no-store",
  });
  const data = await response.json().catch(() => ({}));
  return NextResponse.json(response.ok ? data : { error: data.detail || "No se pudo guardar el modelo del artista." }, { status: response.status });
}
