import type { NextRequest } from "next/server";

export const dynamic = "force-dynamic";
type Context = { params: Promise<{ path: string[] }> };

// One browser origin for microphone permission, private downloads and streaming uploads.
// Only the headers needed by the civic API cross the boundary.
async function forward(request: NextRequest, context: Context) {
  const { path } = await context.params;
  if (path.some(part => !part || part === "." || part === ".." || part.includes("/") || part.includes("\\"))) {
    return new Response(null, { status: 400 });
  }
  const base = process.env.API_BASE_URL || "http://127.0.0.1:8000";
  const url = new URL("/v1/" + path.map(encodeURIComponent).join("/"), base);
  url.search = request.nextUrl.search;
  const headers = new Headers();
  for (const key of ["Content-Type", "Authorization", "Accept"]) {
    const value = request.headers.get(key);
    if (value) headers.set(key, value);
  }
  const options: RequestInit & { duplex?: "half" } = {
    method: request.method, headers, redirect: "manual", cache: "no-store", signal: request.signal,
  };
  if (request.body) {
    options.body = request.body;
    options.duplex = "half";
  }
  try {
    const upstream = await fetch(url, options);
    const outgoing = new Headers({ "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" });
    for (const key of ["Content-Type", "Content-Disposition", "Retry-After", "WWW-Authenticate", "X-TTS-Path"]) {
      const value = upstream.headers.get(key);
      if (value) outgoing.set(key, value);
    }
    return new Response(upstream.body, { status: upstream.status, headers: outgoing });
  } catch {
    return Response.json({ detail: "The application server is unavailable. Please try again." },
      { status: 502, headers: { "Cache-Control": "no-store" } });
  }
}
export { forward as GET, forward as POST, forward as DELETE };
