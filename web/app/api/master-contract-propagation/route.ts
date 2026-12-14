import { NextRequest, NextResponse } from "next/server";
import { apiConfig, royaltyHeaders } from "../_auth";

export async function PUT(request: NextRequest) {
  const config = await apiConfig();
  if ("error" in config) return config.error;
  const response = await fetch(`${config.apiUrl}/master-contract-propagation`, {
    method: "PUT", headers: { ...royaltyHeaders(config), "Content-Type": "application/json" },
    body: await request.text(), cache: "no-store",
  });
  const data = await response.json().catch(() => ({}));
  return NextResponse.json(response.ok ? data : { error: data.detail || "No se pudo actualizar el contrato." }, { status: response.status });
}
