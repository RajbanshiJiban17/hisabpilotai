import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";

async function proxyToApi(
  req: NextRequest,
  context: { params: { path: string[] } },
): Promise<NextResponse> {
  const internalApi = process.env.INTERNAL_API_URL || "http://127.0.0.1:8000";
  const pathJoined = context.params.path.join("/");
  const targetUrl = `${internalApi}/api/v1/${pathJoined}${req.nextUrl.search}`;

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
    const upstream = await fetch(targetUrl, {
      method,
      headers: forwardHeaders,
      body,
      redirect: "manual",
    });

    const respHeaders = new Headers();
    const contentType = upstream.headers.get("content-type");
    if (contentType) respHeaders.set("content-type", contentType);
    const retryAfter = upstream.headers.get("retry-after");
    if (retryAfter) respHeaders.set("retry-after", retryAfter);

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
      { detail: `Backend API is not running or unreachable (${internalApi})` },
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
