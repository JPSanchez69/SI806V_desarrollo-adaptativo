"""HTML de la landing: autocontenido (CSS inline), liviano y sin JavaScript de terceros salvo
Turnstile en el formulario. TODO el contenido variable pasa por html.escape (evita XSS)."""

import re
import unicodedata
from html import escape
from typing import Any

FAMILIA = {
    "TRAFICO": "VENTAS",
    "CONVERSIONES": "VENTAS",
    "LEADS": "LEADS",
    "ALCANCE": "RECONOCIMIENTO",
}


def familia(objetivo: str) -> str:
    """Objetivo del plan → tipo de landing (ventas, contactos o reconocimiento)."""
    return FAMILIA.get(objetivo, "VENTAS")


def slugify(text: str, max_len: int = 40) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    return t[:max_len].strip("-") or "negocio"


def normalizar_oferta(text: str) -> str:
    """Clave estable de la oferta: sin tildes, mayúsculas ni signos; espacios simples."""
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()[:80]


_CSS = """
*{box-sizing:border-box}
body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
color:#1c1b1f;background:#f7f5f2;line-height:1.5}
.wrap{max-width:640px;margin:0 auto;padding:0 16px 40px}
header{padding:20px 16px 8px;max-width:640px;margin:0 auto;font-weight:700;color:#5b4b8a}
.hero img{width:100%;aspect-ratio:1/1;object-fit:cover;border-radius:16px;display:block}
h1{font-size:1.9rem;line-height:1.2;margin:20px 0 8px}
.lead{font-size:1.1rem;color:#49454f;margin:0 0 16px}
ul{padding:0;list-style:none;margin:16px 0}li{background:#fff;border-radius:12px;padding:12px 14px;
margin-bottom:8px;box-shadow:0 1px 2px rgba(0,0,0,.06)}
.btn{display:block;text-align:center;background:#25d366;color:#fff;text-decoration:none;
font-weight:700;padding:16px;border-radius:14px;font-size:1.1rem;margin:16px 0;border:0;
width:100%;cursor:pointer}
.btn.alt{background:#5b4b8a}
form{background:#fff;border-radius:16px;padding:16px;margin-top:16px;
box-shadow:0 1px 3px rgba(0,0,0,.08)}
label{display:block;font-weight:600;margin:10px 0 4px}
input,textarea{width:100%;padding:12px;border:1px solid #cac4d0;border-radius:10px;font:inherit}
.ok{background:#e7f6ec;border-radius:12px;padding:14px;font-weight:600;margin-top:16px;display:none}
.ok:target,.ok.show{display:block}
.err{background:#fde7e9;color:#8c1d18;border-radius:12px;padding:14px;font-weight:600;
margin-top:12px;display:none}.err.show{display:block}
.btn:disabled{opacity:.55;cursor:wait}
footer{max-width:640px;margin:0 auto;padding:16px;color:#79747e;font-size:.8rem}
footer a{color:inherit}
@media (prefers-color-scheme:dark){body{background:#141218;color:#e6e0e9}.lead{color:#cac4d0}
li,form{background:#1d1b20;box-shadow:none}
input,textarea{background:#141218;color:#e6e0e9;border-color:#49454f}
header{color:#cfbcff}.ok{background:#1b3a26}.err{background:#4a1d1d;color:#ffd9d6}}
"""

_UTM_JS = """
<script>
(function(){var q=new URLSearchParams(location.search);
["utm_source","utm_campaign","utm_content"].forEach(function(k){
var e=document.querySelector('input[name="'+k+'"]');if(e&&q.get(k))e.value=q.get(k).slice(0,80);});
if(q.get("gracias")==="1"){var o=document.getElementById("gracias");if(o)o.className="ok show";}
var msgs={captcha:"No pudimos verificar que eres una persona. Espera a que aparezca el visto "+
"bueno de Cloudflare y vuelve a enviar.",datos:"Revisa tu nombre y tu número de celular."};
var er=q.get("error");if(er&&msgs[er]){var x=document.getElementById("error");
if(x){x.textContent=msgs[er];x.className="err show";}}
var w=document.getElementById("wa");if(w&&q.get("utm_content")){w.href+= "?text="+
encodeURIComponent("Hola, vi su anuncio ("+q.get("utm_content").slice(0,20)+")");}})();
</script>
"""


def render_landing(c: dict[str, Any]) -> str:
    """c: negocio, titular, texto, puntos[], imagen_url, whatsapp_url, formulario (bool),
    form_action, turnstile_site_key, ubicacion, privacidad_url, familia."""
    e = lambda v: escape(str(v or ""), quote=True)  # noqa: E731
    puntos = "".join(f"<li>{e(p)}</li>" for p in (c.get("puntos") or [])[:4])
    imagen = (
        f'<div class="hero"><img src="{e(c["imagen_url"])}" alt="{e(c.get("negocio"))}" '
        'loading="eager"></div>'
        if c.get("imagen_url")
        else ""
    )
    wa = (
        f'<a id="wa" class="btn" href="{e(c["whatsapp_url"])}" rel="noopener">'
        "Escríbenos por WhatsApp</a>"
        if c.get("whatsapp_url")
        else ""
    )
    form = ""
    if c.get("formulario") and c.get("form_action"):
        ts = c.get("turnstile_site_key")
        widget = (
            f'<div class="cf-turnstile" data-sitekey="{e(ts)}" data-language="es" '
            'data-callback="adaptadsOk" data-expired-callback="adaptadsEspera" '
            'data-error-callback="adaptadsEspera"></div>'
            "<script>function adaptadsOk(){var b=document.getElementById('enviar');"
            "if(b){b.disabled=false;b.textContent='Quiero que me contacten';}}"
            "function adaptadsEspera(){var b=document.getElementById('enviar');"
            "if(b){b.disabled=true;b.textContent='Verificando…';}}</script>"
            '<script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer>'
            "</script>"
            if ts
            else ""
        )
        boton = " disabled>Verificando…" if ts else ">Quiero que me contacten"
        form = f"""
<form id="formulario" method="post" action="{e(c["form_action"])}">
  <strong>Déjanos tus datos y te contactamos</strong>
  <label for="n">Nombre</label><input id="n" name="nombre" required maxlength="120"
    autocomplete="name">
  <label for="t">Celular</label><input id="t" name="telefono" required inputmode="tel"
    pattern="[0-9+ ]{{6,20}}" maxlength="20" autocomplete="tel">
  <label for="m">Mensaje (opcional)</label><textarea id="m" name="mensaje" rows="3"
    maxlength="500"></textarea>
  <input type="hidden" name="utm_source"><input type="hidden" name="utm_campaign">
  <input type="hidden" name="utm_content">
  {widget}
  <button id="enviar" class="btn alt" type="submit"{boton}</button>
  <div id="error" class="err" role="alert"></div>
</form>
<div id="gracias" class="ok">¡Gracias! Te contactaremos pronto.</div>"""
    ubic = f"<p>📍 {e(c['ubicacion'])}</p>" if c.get("ubicacion") else ""
    priv = (
        f' · <a href="{e(c["privacidad_url"])}">Privacidad</a>' if c.get("privacidad_url") else ""
    )
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(c.get("titular"))} · {e(c.get("negocio"))}</title>
<meta name="description" content="{e(c.get("texto"))}">
<meta property="og:title" content="{e(c.get("titular"))}">
<meta property="og:description" content="{e(c.get("texto"))}">
{f'<meta property="og:image" content="{e(c["imagen_url"])}">' if c.get("imagen_url") else ""}
<style>{_CSS}</style></head>
<body><header>{e(c.get("negocio"))}</header>
<main class="wrap">{imagen}
<h1>{e(c.get("titular"))}</h1><p class="lead">{e(c.get("texto"))}</p>
<ul>{puntos}</ul>{ubic}{wa}{form}</main>
<footer>{e(c.get("negocio"))}{priv} · Página creada con AdaptAds</footer>
{_UTM_JS}</body></html>"""
