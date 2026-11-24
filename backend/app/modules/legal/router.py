"""Páginas públicas que Meta exige a la app: política de privacidad y eliminación de datos."""

from html import escape

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from app.core.config import Settings, get_settings

router = APIRouter(include_in_schema=False)

_BASE = """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{titulo} · AdaptAds</title>
<style>
 body{{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;max-width:760px;
 margin:0 auto;padding:24px 16px;line-height:1.6;color:#1f2328;background:#fff}}
 h1{{font-size:1.6rem}} h2{{font-size:1.15rem;margin-top:1.6rem}}
 .nota{{color:#57606a;font-size:.9rem}}
 @media (prefers-color-scheme: dark){{body{{color:#e6edf3;background:#0d1117}}
 .nota{{color:#8b949e}}}}
</style></head><body>
<h1>{titulo}</h1>
{cuerpo}
<p class="nota">AdaptAds es un proyecto académico del curso SI806V (Sistemas Adaptativos),
Universidad Nacional de Ingeniería, Lima, Perú. Última actualización: 23 de noviembre de 2026.</p>
</body></html>"""

PRIVACIDAD = """
<p>AdaptAds ayuda a pequeños negocios a planificar y publicar anuncios en Facebook e Instagram.
Esta política explica qué datos usamos y para qué.</p>
<h2>Datos que recopilamos</h2>
<ul>
<li><b>Cuenta:</b> correo electrónico e identificador de usuario (Supabase Auth).</li>
<li><b>Negocio:</b> nombre, rubro, ubicación, número de WhatsApp y las respuestas que das al
asistente para conocer tu negocio.</li>
<li><b>Campañas:</b> presupuestos, textos de anuncios, la foto que subes y los identificadores
de las campañas creadas en Meta.</li>
<li><b>Métricas de Meta:</b> impresiones, clics, gasto y resultados de tus anuncios.</li>
<li><b>Contactos de tus landings:</b> los datos que tus clientes dejan en el formulario
(nombre, teléfono, mensaje), solo para tu negocio.</li>
</ul>
<h2>Para qué los usamos</h2>
<ul>
<li>Crear, pausar y optimizar tus campañas en la Marketing API de Meta.</li>
<li>Generar propuestas con inteligencia artificial (Google Vertex AI). Los textos se envían al
modelo solo para generar la propuesta; no se usan para entrenarlo.</li>
<li>Mostrarte resultados y aprender qué funciona mejor para tu negocio.</li>
</ul>
<h2>Con quién se comparten</h2>
<p>Solo con los proveedores necesarios para operar: Meta Platforms (anuncios), Google Cloud
(servidores e IA), Supabase (base de datos) y Cloudflare (landings). No vendemos datos.</p>
<h2>Conservación y seguridad</h2>
<p>Los datos se guardan cifrados en tránsito, con acceso restringido por organización. Se
conservan mientras tu cuenta esté activa o hasta que pidas eliminarlos.</p>
<h2>Tus derechos</h2>
<p>Puedes acceder, corregir o eliminar tus datos (Ley N.° 29733 de Protección de Datos
Personales del Perú). Ver <a href="/eliminacion-de-datos">eliminación de datos</a> o escribe a
{contacto}.</p>
"""

ELIMINACION = """
<p>Puedes pedir que eliminemos todos los datos de tu cuenta y de tu negocio en AdaptAds.</p>
<h2>Cómo solicitarlo</h2>
<ol>
<li>Escribe a {contacto} desde el correo de tu cuenta, con el
asunto <b>"Eliminar mis datos"</b>.</li>
<li>Confirmaremos la solicitud y eliminaremos tu cuenta, tus organizaciones, planes, fotos,
métricas y contactos en un plazo máximo de 30 días.</li>
<li>Te enviaremos una confirmación cuando termine.</li>
</ol>
<h2>Si conectaste Facebook</h2>
<p>También puedes quitar el acceso de AdaptAds desde Facebook: <b>Configuración y privacidad →
Configuración → Integraciones comerciales</b> (o Apps y sitios web) → AdaptAds → Eliminar.</p>
<p>Las campañas ya publicadas en tu cuenta publicitaria de Meta son tuyas y siguen en Meta; puedes
borrarlas desde el Administrador de anuncios.</p>
"""


def _contacto(settings: Settings) -> str:
    email = escape(settings.legal_contact_email.strip())
    if not email:
        return "el correo de soporte del equipo AdaptAds"
    return f'<a href="mailto:{email}">{email}</a>'


@router.get("/privacidad", response_class=HTMLResponse)
async def privacidad(settings: Settings = Depends(get_settings)) -> str:
    cuerpo = PRIVACIDAD.format(contacto=_contacto(settings))
    return _BASE.format(titulo="Política de privacidad", cuerpo=cuerpo)


@router.get("/eliminacion-de-datos", response_class=HTMLResponse)
async def eliminacion(settings: Settings = Depends(get_settings)) -> str:
    cuerpo = ELIMINACION.format(contacto=_contacto(settings))
    return _BASE.format(titulo="Eliminación de datos", cuerpo=cuerpo)
