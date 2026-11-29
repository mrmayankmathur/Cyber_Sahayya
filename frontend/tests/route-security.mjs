import assert from "node:assert/strict";
import test from "node:test";
import { NextRequest } from "next/server.js";
import { POST } from "../app/v1/[...path]/route.ts";

test("the HTTPS gateway preserves private cookie attributes and the configured public origin", async t => {
  const origin = "https://demo.example.test";
  const cookie = "nagrik_session=synthetic; Path=/; HttpOnly; SameSite=Strict; Secure; Max-Age=7200";
  const previous = process.env.PUBLIC_ORIGIN;
  process.env.PUBLIC_ORIGIN = origin + "/";
  t.after(() => {
    if (previous === undefined) delete process.env.PUBLIC_ORIGIN;
    else process.env.PUBLIC_ORIGIN = previous;
  });
  const upstream = t.mock.method(globalThis, "fetch", async (_url, { headers }) => {
    assert.equal(headers.get("Origin"), origin);
    assert.equal(headers.get("Cookie"), "nagrik_session=synthetic");
    assert.equal(headers.get("X-CSRF-Token"), "synthetic-proof");
    for (const name of ["Authorization", "Forwarded", "X-Forwarded-Host", "X-Forwarded-Proto"]) {
      assert.equal(headers.has(name), false);
    }
    return Response.json({revision: 0}, {headers: {"Set-Cookie": cookie}});
  });
  const context = {params:Promise.resolve({path:["sessions"]})};
  const request = requestOrigin => new NextRequest("http://internal-web:3000/v1/sessions", {method:"POST", headers:{
    "Host":"internal-web:3000", "Origin":requestOrigin, "Cookie":"other=unrelated; nagrik_session=synthetic",
    "Authorization":"Bearer synthetic-old-client", "Forwarded":"host=other.example.test", "X-Forwarded-Host":"other.example.test",
    "X-Forwarded-Proto":"http", "X-CSRF-Token":"synthetic-proof",
  }});
  const response = await POST(request(origin), context);
  assert.equal(response.status, 200);
  assert.deepEqual(response.headers.getSetCookie(), [cookie]);
  assert.equal(response.headers.get("Cache-Control"), "no-store");
  assert.equal((await POST(request("https://other.example.test"), context)).status, 403);
  assert.equal(upstream.mock.callCount(), 1);
});
