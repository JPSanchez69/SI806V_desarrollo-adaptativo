# AdaptAds — SI806V Desarrollo Adaptativo

Sistema móvil (Flutter) para planificar, optimizar de forma adaptativa y lanzar campañas de marketing en Meta, con landing page generada por campaña.

La documentación de arquitectura (ADRs, contrato de APIs, modelo de datos, roadmap) vive fuera de este repo, en `../docs/`.

## Estructura

| Carpeta | Contenido |
|---|---|
| `backend/` | API REST propia — Python 3.12 + FastAPI (Cloud Run: servicios `api` y `worker`) |
| `supabase/migrations/` | Migraciones SQL de Postgres (fuente de verdad del esquema, incluye RLS) |
| `mobile/` | App Flutter (Android / iOS) — semana 1-2 |
| `landing-worker/` | Cloudflare Worker que sirve las landings desde R2 — semana 2 |
| `infra/` | Scripts de aprovisionamiento GCP |
| `.github/workflows/` | CI (tests) y CD (deploy a Cloud Run) |

## Backend en local

```bash
cd backend
python -m venv .venv
source .venv/Scripts/activate   # Windows Git Bash; en Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env            # completar valores
uvicorn app.main:app --reload
```

- Swagger: http://localhost:8000/docs
- Pruebas: `pytest` (unitarias con repositorios en memoria)
- Integración contra Supabase (requiere `DATABASE_URL` en `.env`; todo se revierte): `RUN_DB_TESTS=1 pytest tests/integration`
- Lint: `ruff check .`

## Base de datos

Proyecto Supabase `adaptads-dev` (región `sa-east-1`). Las migraciones están en `supabase/migrations/` y se aplican con la Supabase CLI (`supabase db push`) o desde el conector MCP. Nunca se edita el esquema a mano desde el panel.

## Despliegue

Push a `main` con cambios en `backend/` → GitHub Actions ejecuta pruebas, construye la imagen y la despliega en Cloud Run. Configuración inicial: ver `infra/gcp-setup.sh`.

## Convenciones

- Ramas: `feat/<tema>`, `fix/<tema>`; PR a `main` con CI en verde.
- Commits: [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `chore:`, `docs:`, `test:`).
- Secretos: nunca en el repo. Local en `backend/.env` (ignorado), nube en Secret Manager.
