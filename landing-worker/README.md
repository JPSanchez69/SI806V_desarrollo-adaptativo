# landing-worker/

Cloudflare Worker en la ruta `*.<dominio>/*`: toma el subdominio como `slug` y sirve `landings/{slug}/index.html` desde R2 con `Content-Type: text/html`. Se implementa en la semana 2 (ver `../docs/01-decisiones-arquitectura.md`, ADR-005).
