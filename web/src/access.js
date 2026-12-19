// Verifies the Cloudflare Access login token (the Cf-Access-Jwt-Assertion header).
// Cloudflare Access already blocks anyone not on the policy before a request reaches
// this Worker. Checking the token here too means the page stays closed if the Access
// app is ever misconfigured, removed, or the Worker is reached some other way.

const enc = new TextEncoder();
let jwksCache = { url: null, keys: null, at: 0 };

function b64urlToBytes(s) {
  s = s.replace(/-/g, "+").replace(/_/g, "/");
  while (s.length % 4) s += "=";
  const bin = atob(s);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}
const decodeJSON = (part) => JSON.parse(new TextDecoder().decode(b64urlToBytes(part)));

export function teamOrigin(teamDomain) {
  const t = String(teamDomain || "").trim().replace(/^https?:\/\//, "").replace(/\/+$/, "");
  if (!t) return null;
  return "https://" + (t.includes(".") ? t : `${t}.cloudflareaccess.com`);
}

async function getKeys(certsUrl, fetchImpl) {
  const now = Date.now();
  if (jwksCache.url === certsUrl && jwksCache.keys && now - jwksCache.at < 10 * 60 * 1000) return jwksCache.keys;
  const res = await fetchImpl(certsUrl);
  if (!res.ok) throw new Error(`certs fetch failed: ${res.status}`);
  const { keys } = await res.json();
  jwksCache = { url: certsUrl, keys, at: now };
  return keys;
}

// Returns the verified claims, or throws. `opts.now` and `opts.fetch` are for tests.
export async function verifyAccessJwt(token, { teamDomain, aud, allowedEmail, now, fetch: fetchImpl = fetch } = {}) {
  const origin = teamOrigin(teamDomain);
  if (!origin || !aud) throw new Error("Access is not configured (ACCESS_TEAM_DOMAIN / ACCESS_AUD)");
  if (!token) throw new Error("missing Access token");
  const parts = token.split(".");
  if (parts.length !== 3) throw new Error("malformed token");
  const header = decodeJSON(parts[0]);
  const claims = decodeJSON(parts[1]);
  if (header.alg !== "RS256") throw new Error("unexpected alg");

  const keys = await getKeys(`${origin}/cdn-cgi/access/certs`, fetchImpl);
  const jwk = keys.find((k) => k.kid === header.kid);
  if (!jwk) throw new Error("unknown signing key");
  const key = await crypto.subtle.importKey("jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
  const ok = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, b64urlToBytes(parts[2]), enc.encode(`${parts[0]}.${parts[1]}`));
  if (!ok) throw new Error("bad signature");

  const t = Math.floor((now ?? Date.now()) / 1000);
  if (typeof claims.exp !== "number" || claims.exp < t - 30) throw new Error("token expired");
  if (typeof claims.nbf === "number" && claims.nbf > t + 30) throw new Error("token not yet valid");
  if (claims.iss !== origin) throw new Error("wrong issuer");
  const auds = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
  if (!auds.includes(aud)) throw new Error("wrong audience");
  if (allowedEmail) {
    const allowed = String(allowedEmail).toLowerCase().split(",").map((s) => s.trim()).filter(Boolean);
    if (!allowed.includes(String(claims.email || "").toLowerCase())) throw new Error("email not allowed");
  }
  return claims;
}

export function _resetCache() { jwksCache = { url: null, keys: null, at: 0 }; }
