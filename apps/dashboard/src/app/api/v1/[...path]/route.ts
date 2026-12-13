import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";

function isUnsafeSegment(seg: string): boolean {
  if (!seg || seg === "." || seg === "..") return true;
  if (seg.includes("\\") || seg.includes("@") || /[\r\n\0]/.test(seg)) return true;
  try {
    const decoded = decodeURIComponent(seg);
    if (decoded === "." || decoded === ".." || decoded.includes("/") || decoded.includes("\\")) {
      return true;
    }
  } catch {
    return true;
  }
  return false;
}

async function proxyToApi(
  req: NextRequest,
  context: { params: { path: string[] } },
): Promise<NextResponse> {
  const internalApi = process.env.INTERNAL_API_URL || "http://127.0.0.1:8000";
  const segments = context.params.path ?? [];
  if (segments.length === 0 || segments.some(isUnsafeSegment)) {
    return NextResponse.json({ detail: "Invalid API proxy path" }, { status: 400 });
  }

  const pathJoined = segments.join("/");
  const baseUrl = new URL(internalApi);
  const resolved = new URL(`/api/v1/${pathJoined}${req.nextUrl.search}`, baseUrl);
  if (resolved.origin !== baseUrl.origin || !resolved.pathname.startsWith("/api/v1/")) {
    return NextResponse.json({ detail: "Blocked API proxy target" }, { status: 400 });
  }

  const forwardHeaders = new Headers();
  const passthroughHeaders = [
    "content-type",
    "cookie",
    "x-csrf-token",
    "x-request-id",
    "user-agent",
  ];
  for (const name of passthroughHeaders) {
    const val = req.headers.get(name);
    if (val) forwardHeaders.set(name, val);
  }

  const method = req.method.toUpperCase();
  const body =
    method === "GET" || method === "HEAD" ? undefined : await req.arrayBuffer();

  try {
    const upstream = await fetch(resolved.toString(), {
      method,
      headers: forwardHeaders,
      body,
      redirect: "manual",
    });

    const respHeaders = new Headers();
    const passthroughResp = ["content-type", "content-disposition", "retry-after", "x-request-id"];
    for (const h of passthroughResp) {
      const val = upstream.headers.get(h);
      if (val) respHeaders.set(h, val);
    }

    const setCookies = upstream.headers.getSetCookie?.() ?? [];
    for (const sc of setCookies) {
      respHeaders.append("set-cookie", sc);
    }

    const respBody = await upstream.arrayBuffer();
    return new NextResponse(respBody, {
      status: upstream.status,
      headers: respHeaders,
    });
  } catch {
    return NextResponse.json(
      { detail: "Backend API is temporarily unavailable" },
      { status: 502 },
    );
  }
}

export async function GET(req: NextRequest, ctx: { params: { path: string[] } }) {
  return proxyToApi(req, ctx);
}

export async function POST(req: NextRequest, ctx: { params: { path: string[] } }) {
  return proxyToApi(req, ctx);
}

export async function PATCH(req: NextRequest, ctx: { params: { path: string[] } }) {
  return proxyToApi(req, ctx);
}

export async function PUT(req: NextRequest, ctx: { params: { path: string[] } }) {
  return proxyToApi(req, ctx);
}

export async function DELETE(req: NextRequest, ctx: { params: { path: string[] } }) {
  return proxyToApi(req, ctx);
}
