// Worker de AdaptAds: sirve las landings y sus imágenes desde R2 (bucket privado).
//   /{slug}          → landings/{slug}/index.html
//   /img/{archivo}   → img/{archivo}
// Todo lo demás → 404. Sin lógica de negocio: el backend genera el HTML.

const SLUG = /^[a-z0-9][a-z0-9-]{2,80}$/;
const IMG = /^[a-f0-9]{8,64}\.(jpg|png)$/;

function notFound() {
  return new Response(
    '<!doctype html><meta charset="utf-8"><title>No encontrada</title>' +
      '<p style="font-family:system-ui;padding:24px">Esta página no existe.</p>',
    { status: 404, headers: { "content-type": "text/html; charset=utf-8" } },
  );
}

export default {
  async fetch(request, env) {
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
    const obj = await env.BUCKET.get(key);
    if (!obj) return notFound();
    return new Response(request.method === "HEAD" ? null : obj.body, {
      headers: {
        "content-type": type,
        "cache-control": cache,
        "x-content-type-options": "nosniff",
        "referrer-policy": "strict-origin-when-cross-origin",
      },
    });
  },
};
