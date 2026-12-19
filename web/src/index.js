// Margin HQ: the private web dashboard, served at app.marginfinance.co.
// Data comes from Workers KV (key "dashboard"), written by the scheduled sync job.
import template from "./dashboard.html";
import { verifyAccessJwt } from "./access.js";

const SECURITY_HEADERS = {
  "Cache-Control": "no-store, private",
  "X-Robots-Tag": "noindex, nofollow",
  "X-Frame-Options": "DENY",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "no-referrer",
  "Content-Security-Policy":
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
};

const respond = (body, status = 200, type = "text/html; charset=utf-8") =>
  new Response(body, { status, headers: { "Content-Type": type, ...SECURITY_HEADERS } });

export function renderPage(dataJson) {
  const payload = (dataJson || "null").replace(/<\//g, "<\\/");
  return template.replace("/*__MARGIN_DATA__*/null", () => payload);
}

export default {
  async fetch(request, env, ctx, deps = {}) {
    const url = new URL(request.url);
    if (url.pathname === "/robots.txt") return respond("User-agent: *\nDisallow: /\n", 200, "text/plain");

    try {
      await verifyAccessJwt(request.headers.get("Cf-Access-Jwt-Assertion"), {
        teamDomain: env.ACCESS_TEAM_DOMAIN,
        aud: env.ACCESS_AUD,
        allowedEmail: env.ALLOWED_EMAIL,
        fetch: deps.fetch,
      });
    } catch (e) {
      console.log("access denied:", e.message);
      return respond("Forbidden", 403, "text/plain");
    }

    if (url.pathname === "/" || url.pathname === "/index.html") {
      const data = await env.MARGIN_KV.get("dashboard");
      return respond(renderPage(data));
    }
    if (url.pathname === "/api/data") {
      const data = await env.MARGIN_KV.get("dashboard");
      return respond(data || "null", 200, "application/json");
    }
    return respond("Not found", 404, "text/plain");
  },
};
