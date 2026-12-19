import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import worker, { renderPage } from "../src/index.js";
import { verifyAccessJwt, _resetCache, teamOrigin } from "../src/access.js";

const TEAM = "margin-team";
const ORIGIN = "https://margin-team.cloudflareaccess.com";
const AUD = "aud-123";
const b64url = (buf) => Buffer.from(buf).toString("base64").replace(/=+$/, "").replace(/\+/g, "-").replace(/\//g, "_");

const pair = await crypto.subtle.generateKey(
  { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" }, true, ["sign", "verify"]);
const other = await crypto.subtle.generateKey(
  { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" }, true, ["sign", "verify"]);
const jwk = { ...(await crypto.subtle.exportKey("jwk", pair.publicKey)), kid: "k1", alg: "RS256" };

const fakeFetch = async (url) => {
  assert.equal(url, `${ORIGIN}/cdn-cgi/access/certs`);
  return new Response(JSON.stringify({ keys: [jwk] }));
};

async function sign(claims, { key = pair.privateKey, kid = "k1", alg = "RS256" } = {}) {
  const h = b64url(JSON.stringify({ alg, kid, typ: "JWT" }));
  const p = b64url(JSON.stringify(claims));
  const sig = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, new TextEncoder().encode(`${h}.${p}`));
  return `${h}.${p}.${b64url(sig)}`;
}
const now = Math.floor(Date.now() / 1000);
const good = { iss: ORIGIN, aud: [AUD], email: "luke@example.com", exp: now + 3600, iat: now };
const opts = { teamDomain: TEAM, aud: AUD, fetch: fakeFetch };

beforeEach(() => _resetCache());

test("team domain forms", () => {
  assert.equal(teamOrigin("margin-team"), ORIGIN);
  assert.equal(teamOrigin("https://margin-team.cloudflareaccess.com/"), ORIGIN);
  assert.equal(teamOrigin(""), null);
});

test("accepts a valid token", async () => {
  const claims = await verifyAccessJwt(await sign(good), opts);
  assert.equal(claims.email, "luke@example.com");
});

test("rejects bad tokens", async () => {
  const cases = {
    "wrong key": await sign(good, { key: other.privateKey }),
    "wrong aud": await sign({ ...good, aud: ["nope"] }),
    "wrong iss": await sign({ ...good, iss: "https://evil.cloudflareaccess.com" }),
    "expired": await sign({ ...good, exp: now - 600 }),
    "unknown kid": await sign(good, { kid: "k2" }),
    "alg none": (await sign(good)).split(".").slice(0, 2).join(".") + ".",
  };
  for (const [name, tok] of Object.entries(cases)) {
    await assert.rejects(verifyAccessJwt(tok, opts), undefined, name);
  }
  await assert.rejects(verifyAccessJwt(null, opts));
  await assert.rejects(verifyAccessJwt(await sign(good), { ...opts, aud: "" }), /not configured/);
  await assert.rejects(verifyAccessJwt(await sign(good), { ...opts, allowedEmail: "someone@else.com" }), /email/);
  await verifyAccessJwt(await sign(good), { ...opts, allowedEmail: "Luke@Example.com" });
});

const env = (data) => ({
  ACCESS_TEAM_DOMAIN: TEAM, ACCESS_AUD: AUD,
  MARGIN_KV: { get: async (k) => (k === "dashboard" ? data : null) },
});
const req = async (path, token) => new Request("https://app.marginfinance.co" + path,
  { headers: token ? { "Cf-Access-Jwt-Assertion": token } : {} });

test("worker blocks without a valid login and serves with one", async () => {
  const data = JSON.stringify({ months: [{ month: "2026-12-01" }], goals: [], note: "</script><b>" });
  let res = await worker.fetch(await req("/"), env(data), {}, { fetch: fakeFetch });
  assert.equal(res.status, 403);
  assert.equal(await res.text(), "Forbidden");

  res = await worker.fetch(await req("/", await sign(good)), env(data), {}, { fetch: fakeFetch });
  assert.equal(res.status, 200);
  assert.match(res.headers.get("Cache-Control"), /no-store/);
  const html = await res.text();
  assert.ok(html.includes('"2026-12-01"'));
  assert.ok(!html.includes("</script><b>"), "data must not break out of the script tag");

  res = await worker.fetch(await req("/api/data", await sign(good)), env(data), {}, { fetch: fakeFetch });
  assert.equal(res.status, 200);

  const noConfig = { ...env(data), ACCESS_AUD: undefined };
  res = await worker.fetch(await req("/", await sign(good)), noConfig, {}, { fetch: fakeFetch });
  assert.equal(res.status, 403, "fails closed when Access isn't configured");
});

test("renderPage handles $ patterns in data", () => {
  const html = renderPage(JSON.stringify({ x: "$& $1 $$" }));
  assert.ok(html.includes("$& $1 $$"));
});
