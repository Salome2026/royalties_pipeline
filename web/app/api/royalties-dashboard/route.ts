import { NextRequest, NextResponse } from "next/server";
import { apiConfig, royaltyHeaders } from "../_auth";

function stringifyApiError(value: unknown): string {
  if (!value) return "Error desconocido.";
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map((item) => stringifyApiError(item)).join(" | ");
  if (typeof value === "object") {
    const item = value as { msg?: unknown; loc?: unknown; detail?: unknown; error?: unknown };
    const msg = item.msg || item.detail || item.error;
    const loc = Array.isArray(item.loc) ? item.loc.join(".") : "";
    if (msg) return loc ? `${loc}: ${stringifyApiError(msg)}` : stringifyApiError(msg);
    return JSON.stringify(value);
  }
  return String(value);
}

async function apiError(response: Response) {
  let detail = `Error API ${response.status}`;
  try {
    const payload = await response.json();
    detail = stringifyApiError(payload.detail || payload.error || detail);
  } catch {
    const text = await response.text();
    detail = text || detail;
  }
  return NextResponse.json({ error: detail }, { status: response.status });
}

export async function GET(request: NextRequest) {
  const config = await apiConfig("viewer", true);
  if ("error" in config) return config.error;

  const params = request.nextUrl.searchParams.toString();
  try {
    const response = await fetch(`${config.apiUrl}/royalties-dashboard${params ? `?${params}` : ""}`, {
      headers: {
        ...royaltyHeaders(config),
        "X-VPO-Username": config.user.username,
      },
      cache: "no-store",
      signal: AbortSignal.timeout(60000),
    });

    if (!response.ok) return apiError(response);
    return NextResponse.json(await response.json());
  } catch {
    return NextResponse.json({ error: "El dashboard no respondió a tiempo. Volvé a intentar." }, { status: 504 });
  }
}
