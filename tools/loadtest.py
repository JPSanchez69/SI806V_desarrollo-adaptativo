"""Prueba de carga simple (sin dependencias extra): N usuarios concurrentes durante T segundos.

Uso: python tools/loadtest.py [usuarios] [segundos]
Mide p50/p95/p99 y errores por endpoint público. Los endpoints con sesión se cubren con las
pruebas de integración; aquí se mide la capa pública (API en Cloud Run y landing en Cloudflare).
"""

import asyncio
import statistics
import sys
import time
from collections import defaultdict

import httpx

API = "https://adaptads-api-2yskqouhoq-rj.a.run.app"
LANDING = "https://adaptads-landings.adaptads.workers.dev/mesic-ventas-db54"
OBJETIVOS = [
    ("api /health", f"{API}/health"),
    ("api /api/v1/me (sin sesión → 401)", f"{API}/api/v1/me"),
    ("landing (Cloudflare)", LANDING),
]


async def usuario(client, hasta, res):
    i = 0
    while time.monotonic() < hasta:
        nombre, url = OBJETIVOS[i % len(OBJETIVOS)]
        i += 1
        t = time.monotonic()
        try:
            r = await client.get(url)
            res[nombre].append((time.monotonic() - t, r.status_code))
        except httpx.HTTPError:
            res[nombre].append((time.monotonic() - t, 0))


async def main(usuarios: int, segundos: int) -> None:
    res: dict[str, list[tuple[float, int]]] = defaultdict(list)
    async with httpx.AsyncClient(timeout=30) as c:
        await c.get(f"{API}/health")  # despertar Cloud Run (escala a cero)
        hasta = time.monotonic() + segundos
        await asyncio.gather(*(usuario(c, hasta, res) for _ in range(usuarios)))
    print(f"{usuarios} usuarios concurrentes · {segundos} s")
    for nombre, filas in res.items():
        lat = sorted(x[0] * 1000 for x in filas)
        codigos = defaultdict(int)
        for _, code in filas:
            codigos[code] += 1
        q = statistics.quantiles(lat, n=100)
        print(
            f"- {nombre}: {len(filas)} req ({len(filas) / segundos:.1f}/s) · "
            f"p50 {q[49]:.0f} ms · p95 {q[94]:.0f} ms · p99 {q[98]:.0f} ms · códigos {dict(codigos)}"
        )


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 20,
                     int(sys.argv[2]) if len(sys.argv) > 2 else 60))
