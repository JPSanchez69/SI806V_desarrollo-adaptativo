// Worker de AdaptAds: sirve las landings y sus imágenes desde R2 (bucket privado).
//   /{slug}          → landings/{slug}/index.html
//   /img/{archivo}   → img/{archivo}
// Todo lo demás → 404. Sin lógica de negocio: el backend genera el HTML.

const SLUG = /^[a-z0-9][a-z0-9-]{2,80}$/;
const IMG = /^[a-f0-9]{8,64}\.(jpg|png)$/;
// El formulario solo puede enviarse a la API de AdaptAds; scripts solo propios y Turnstile.
const CSP = [
  "default-src 'none'",
  "img-src 'self' https: data:",
  "style-src 'unsafe-inline'",
  "script-src 'unsafe-inline' https://challenges.cloudflare.com",
  "frame-src https://challenges.cloudflare.com",
  "connect-src https://challenges.cloudflare.com",
  "form-action https://adaptads-api-2yskqouhoq-rj.a.run.app",
  "base-uri 'none'",
  "frame-ancestors 'none'",
].join("; ");

function notFound() {
  return new Response(
    '<!doctype html><meta charset="utf-8"><title>No encontrada</title>' +
      '<p style="font-family:system-ui;padding:24px">Esta página no existe.</p>',
    { status: 404, headers: { "content-type": "text/html; charset=utf-8" } },
  );
}

export default {
  async fetch(request, env, ctx) {
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("Método no permitido", { status: 405 });
    }
    const path = new URL(request.url).pathname.replace(/^\/+|\/+$/g, "");
    let key = null;
    let type = "text/html; charset=utf-8";
    let cache = "public, max-age=60";
    if (path.startsWith("img/")) {
      const file = path.slice(4);
      if (!IMG.test(file)) return notFound();
      key = `img/${file}`;
      type = file.endsWith(".png") ? "image/png" : "image/jpeg";
      cache = "public, max-age=86400, immutable";
    } else if (SLUG.test(path)) {
      key = `landings/${path}/index.html`;
    } else {
      return notFound();
    }
    // Caché del borde de Cloudflare: evita leer R2 en cada visita (60 s para el HTML,
    // así una landing republicada se ve en menos de un minuto).
    const cacheKey = new Request(new URL(request.url).origin + "/" + path, { method: "GET" });
    const edge = caches.default;
    const hit = await edge.match(cacheKey);
    if (hit) {
      return request.method === "HEAD" ? new Response(null, hit) : hit;
    }
    const obj = await env.BUCKET.get(key);
    if (!obj) return notFound();
    const res = new Response(obj.body, {
      headers: {
        "content-type": type,
        "cache-control": cache,
        "x-content-type-options": "nosniff",
        "referrer-policy": "strict-origin-when-cross-origin",
        ...(type.startsWith("text/html") ? { "content-security-policy": CSP } : {}),
      },
    });
    ctx.waitUntil(edge.put(cacheKey, res.clone()));
    return request.method === "HEAD" ? new Response(null, res) : res;
  },
};
