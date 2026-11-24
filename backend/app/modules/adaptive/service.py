"""Casos de uso del ciclo adaptativo.

- AdaptiveService (worker, cada hora): trae las métricas REALES de Meta por anuncio, y una
  vez al día corre el ciclo (engine.ciclo) sobre los planes ACTIVOS y APLICA las decisiones en
  Meta: pausa variantes y mueve presupuesto entre conjuntos de anuncios. Al terminar el plan,
  guarda lo aprendido en la memoria del negocio para la siguiente propuesta.
- DemoService (API): crea la ÚNICA campaña de demostración de la organización, con métricas
  SIMULADAS que pasan por el mismo ciclo. Nunca toca Meta ni la memoria del negocio.
"""

import logging
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from app.modules.adaptive.engine import (
    CENT,
    ChannelState,
    Decision,
    InsightRow,
    aprendizaje,
    ciclo,
)
from app.modules.adaptive.repository import AdaptiveRepository, AgentDecision
from app.modules.adaptive.simulation import simular
from app.modules.agent.profile import BusinessProfile, completitud
from app.modules.agent.repository import AgentRepository
from app.modules.landings.repository import LandingRepository
from app.modules.meta.graph import MetaApiError, MetaInsightsPort
from app.modules.meta.mapping import to_minor_units
from app.modules.meta.repository import MetaCampaign, MetaCampaignRepository
from app.modules.organizations.deps import OrgContext
from app.modules.plans.domain import Channel, Plan
from app.modules.plans.repository import PlanRepository
from app.shared.types import utcnow

log = logging.getLogger("adaptads.adaptive")

# Qué cuenta como "resultado" según el objetivo del plan (action_type de Meta).
RESULT_ACTIONS: dict[str, tuple[str, ...]] = {
    "LEADS": (
        "lead",
        "onsite_conversion.lead_grouped",
        "onsite_conversion.messaging_conversation_started_7d",
    ),
    "CONVERSIONES": (
        "offsite_conversion.fb_pixel_purchase",
        "purchase",
        "onsite_conversion.messaging_conversation_started_7d",
        "lead",
    ),
    "TRAFICO": ("landing_page_view", "link_click"),
    "ALCANCE": ("link_click",),
}
DIAS_SYNC = 7
MAX_HISTORIAL = 10


def parse_insight(raw: dict[str, Any], objetivo: str, tipo: str, variante: int) -> InsightRow:
    """Fila de /insights de Meta → InsightRow. Resultado = acciones del objetivo (o clics)."""
    acciones = {a.get("action_type"): int(float(a.get("value", 0))) for a in raw.get("actions", [])}
    tipos = RESULT_ACTIONS.get(objetivo, ("link_click",))
    resultados = next((acciones[t] for t in tipos if acciones.get(t)), 0)
    clics = int(raw.get("clicks", 0) or 0)
    return InsightRow(
        tipo_canal=tipo,
        variante=variante,
        fecha=date.fromisoformat(raw["date_start"]),
        impresiones=int(raw.get("impressions", 0) or 0),
        alcance=int(raw.get("reach", 0) or 0),
        clics=clics,
        gasto=Decimal(str(raw.get("spend", "0") or "0")).quantize(CENT),
        resultados=resultados or (clics if objetivo == "ALCANCE" else 0),
    )


def sumar_leads(
    rows: list[InsightRow], leads: dict[tuple[str, int, date], int]
) -> list[InsightRow]:
    """Suma a los resultados de Meta los contactos que dejó cada anuncio en la landing."""
    if not leads:
        return rows
    restantes = dict(leads)
    out = []
    for r in rows:
        extra = restantes.pop((r.tipo_canal, r.variante, r.fecha), 0)
        out.append(replace(r, resultados=r.resultados + extra) if extra else r)
    return out


def total_canal(plan: Plan, ch: Channel) -> Decimal:
    """Presupuesto del canal para todo el plan (en DAILY, `presupuesto_asignado` es diario)."""
    if ch.budget_type == "DAILY":
        return ch.presupuesto_asignado * plan.dias
    return ch.presupuesto_asignado


def _decisiones(
    plan: Plan, items: list[Decision], fuente: str, dia: date, aplicadas: set[str]
) -> list[AgentDecision]:
    return [
        AgentDecision(
            organization_id=plan.organization_id,
            plan_id=plan.id,
            tipo=d.tipo,
            motivo=d.motivo,
            detalle=d.detalle,
            aplicada=d.tipo in aplicadas,
            fuente=fuente,
            dia=dia,
        )
        for d in items
    ]


class AdaptiveService:
    def __init__(
        self,
        plans: PlanRepository,
        metas: MetaCampaignRepository,
        repo: AdaptiveRepository,
        meta: MetaInsightsPort,
        agent: AgentRepository | None = None,
        hoy: date | None = None,
        landings: "LandingRepository | None" = None,
    ) -> None:
        self._plans = plans
        self._metas = metas
        self._repo = repo
        self._meta = meta
        self._agent = agent
        self._landings = landings  # contactos de la landing por anuncio (utm_content)
        self._hoy = hoy or date.today()

    async def sync_all(self) -> dict[str, int]:
        hechos = errores = 0
        for org_id, plan_id in await self._repo.plans_to_sync():
            try:
                await self.sync_plan(org_id, plan_id)
                hechos += 1
            except Exception:  # noqa: BLE001 — un plan con error no frena a los demás
                log.exception("ciclo adaptativo falló para el plan %s", plan_id)
                errores += 1
        return {"planes": hechos, "errores": errores}

    async def sync_plan(self, org_id: UUID, plan_id: UUID) -> list[AgentDecision]:
        plan = await self._plans.get(org_id, plan_id)
        if plan is None or plan.es_demo:
            return []
        rows = await self._metas.list_for_plan(plan.id)
        tipo = {c.id: c.tipo_canal for c in plan.channels}
        desde = max(plan.fecha_inicio, self._hoy - timedelta(days=DIAS_SYNC))
        nuevas: list[InsightRow] = []
        ad_ids: dict[tuple[str, int], str] = {}
        for r in rows:
            for a in r.meta_ads:
                if not a.get("ad_id") or r.channel_id not in tipo:
                    continue
                key = (tipo[r.channel_id], int(a["variante"]))
                ad_ids[key] = a["ad_id"]
                for raw in await self._meta.insights(a["ad_id"], desde, self._hoy):
                    nuevas.append(parse_insight(raw, plan.objetivo, *key))
        if self._landings is not None:
            nuevas = sumar_leads(nuevas, await self._landings.leads_by_ad(plan.id))
        await self._repo.upsert_insights(plan.organization_id, plan.id, nuevas, "REAL", ad_ids)
        await self._repo.commit()

        if plan.estado != "ACTIVO":
            return []
        ultimas = await self._repo.list_decisions(plan.id, limit=1)
        if ultimas and ultimas[0].dia == self._hoy:
            return []  # el ciclo corre una vez al día; las métricas sí se actualizan cada hora
        if self._hoy > plan.fecha_fin:
            return await self._finalizar(plan)
        return await self._ciclo(plan, rows)

    async def _ciclo(self, plan: Plan, rows: list[MetaCampaign]) -> list[AgentDecision]:
        insights = await self._repo.list_insights(plan.id, "REAL")
        por_canal = {r.channel_id: r for r in rows}
        canales = [
            ChannelState(
                ch.tipo_canal,
                total_canal(plan, ch),
                {
                    int(a["variante"])
                    for a in por_canal[ch.id].meta_ads
                    if a.get("ad_id") and not a.get("pausado")
                },
            )
            for ch in plan.channels
            if ch.id in por_canal
        ]
        res = ciclo(
            canales=canales,
            rows=insights,
            total=sum((c.total for c in canales), Decimal("0")),
            moneda=plan.moneda,
            hoy=self._hoy,
            fecha_fin=plan.fecha_fin,
            seed=int(plan.id.int % 10_000) + self._hoy.toordinal(),
        )
        aplicadas: set[str] = set()
        try:
            if res.pausar:
                await self._pausar(plan, rows, res.pausar)
                aplicadas.add("PAUSAR_VARIANTE")
            if res.nuevos_totales:
                await self._redistribuir(plan, rows, insights, res.nuevos_totales)
                aplicadas.add("REDISTRIBUIR")
        except MetaApiError as exc:
            log.warning("no se pudo aplicar en Meta (%s): %s", plan.id, exc.describe())
        out = _decisiones(plan, res.decisiones, "REAL", self._hoy, aplicadas)
        await self._repo.add_decisions(out)
        await self._repo.commit()
        return out

    async def _pausar(
        self, plan: Plan, rows: list[MetaCampaign], pausar: list[tuple[str, int]]
    ) -> None:
        tipo = {c.id: c.tipo_canal for c in plan.channels}
        for r in rows:
            for a in r.meta_ads:
                if (tipo.get(r.channel_id), int(a["variante"])) in pausar and a.get("ad_id"):
                    await self._meta.update_status(a["ad_id"], "PAUSED")
                    a["pausado"] = True
            await self._metas.save(r)
        await self._metas.commit()

    async def _redistribuir(
        self,
        plan: Plan,
        rows: list[MetaCampaign],
        insights: list[InsightRow],
        nuevos: dict[str, Decimal],
    ) -> None:
        adset = {r.channel_id: r.meta_adset_id for r in rows}
        dias_rest = max((plan.fecha_fin - self._hoy).days, 1)
        gastado: dict[str, Decimal] = {}
        for i in insights:
            gastado[i.tipo_canal] = gastado.get(i.tipo_canal, Decimal("0")) + i.gasto
        cambios: list[tuple[Decimal, Channel]] = []
        for ch in plan.channels:
            if ch.tipo_canal not in nuevos or not adset.get(ch.id):
                continue
            nuevo_total = nuevos[ch.tipo_canal]
            if ch.budget_type == "DAILY":
                diario = (
                    (nuevo_total - gastado.get(ch.tipo_canal, Decimal("0"))) / dias_rest
                ).quantize(CENT)
                await self._meta.update_adset_budget(
                    adset[ch.id] or "", daily_minor=to_minor_units(diario)
                )
                nuevo_valor = diario
            else:
                await self._meta.update_adset_budget(
                    adset[ch.id] or "", lifetime_minor=to_minor_units(nuevo_total)
                )
                nuevo_valor = nuevo_total
            cambios.append((nuevo_valor - ch.presupuesto_asignado, ch))
            ch.presupuesto_asignado = nuevo_valor
            ch.updated_at = utcnow()
        # Primero los que bajan: el trigger Σ canales ≤ total se valida fila por fila.
        for _, ch in sorted(cambios, key=lambda x: x[0]):
            await self._plans.update_channel(ch)
        await self._plans.commit()

    async def _finalizar(self, plan: Plan) -> list[AgentDecision]:
        """Plan terminado: guardar lo aprendido en la memoria del negocio."""
        insights = await self._repo.list_insights(plan.id, "REAL")
        resumen = aprendizaje(insights, {})
        dec = Decision("APRENDIZAJE", _texto_aprendizaje(resumen), resumen)
        out = _decisiones(plan, [dec], "REAL", self._hoy, {"APRENDIZAJE"})
        await self._repo.add_decisions(out)
        if self._agent is not None and insights:
            stored = await self._agent.get_profile(plan.organization_id)
            perfil = stored.profile if stored else BusinessProfile()
            perfil.historial_resultados = [
                {"plan": plan.nombre, "fin": plan.fecha_fin.isoformat(), **resumen},
                *perfil.historial_resultados,
            ][:MAX_HISTORIAL]
            await self._agent.save_profile(plan.organization_id, perfil, completitud(perfil), None)
        plan.estado = "FINALIZADO"
        plan.updated_at = utcnow()
        await self._plans.update(plan)
        await self._plans.commit()
        await self._repo.commit()
        return out


def _texto_aprendizaje(r: dict[str, Any]) -> str:
    if not r.get("mejor_canal"):
        return "La campaña terminó sin métricas suficientes para aprender."
    partes = [f"El mejor canal fue {r['mejor_canal']}."]
    mejor = r.get("mejor_anuncio")
    if mejor:
        texto = f" («{mejor['texto']}»)" if mejor.get("texto") else ""
        partes.append(
            f"El mejor anuncio fue {mejor['tipo_canal']} variante {mejor['variante']}{texto}, con "
            f"{mejor['resultados_por_sol']} resultados por sol."
        )
    peor = r.get("peor_anuncio")
    if peor:
        partes.append(
            f"El de menor rendimiento fue {peor['tipo_canal']} variante {peor['variante']} "
            f"({peor['resultados_por_sol']} por sol)."
        )
    partes.append("La próxima propuesta tomará esto en cuenta.")
    return " ".join(partes)


DEMO_TEXTOS = {
    ("FACEBOOK", 1): "Pide hoy por WhatsApp y recíbelo en casa.",
    ("FACEBOOK", 2): "Conoce nuestro menú y separa tu pedido.",
    ("INSTAGRAM", 1): "Antójate: escríbenos y te atendemos al toque.",
    ("INSTAGRAM", 2): "Mira lo nuevo que preparamos para ti.",
}
DEMO_TOTAL = Decimal("900.00")
DEMO_NOMBRE = "Demostración · ciclo adaptativo (simulación)"


class DemoService:
    def __init__(self, plans: PlanRepository, repo: AdaptiveRepository) -> None:
        self._plans = plans
        self._repo = repo

    async def create(self, ctx: OrgContext, hoy: date | None = None) -> tuple[Plan, bool]:
        """Devuelve (plan demo, creado). Una sola demo por organización."""
        existentes, _ = await self._plans.search(ctx.org_id, None, 100, 0)
        demo = next((p for p in existentes if p.es_demo), None)
        if demo is not None:
            return demo, False

        hoy = hoy or date.today()
        inicio, fin = hoy - timedelta(days=13), hoy + timedelta(days=7)
        now = utcnow()
        plan = Plan(
            id=uuid4(),
            organization_id=ctx.org_id,
            nombre=DEMO_NOMBRE,
            objetivo="LEADS",
            presupuesto_total=DEMO_TOTAL,
            moneda="PEN",
            fecha_inicio=inicio,
            fecha_fin=fin,
            estado="ACTIVO",
            descripcion_negocio="Campaña de ejemplo con métricas simuladas: no se publica en Meta.",
            created_by=ctx.user_id,
            created_at=now,
            updated_at=now,
            es_demo=True,
        )
        await self._plans.add(plan)
        await self._plans.commit()  # el plan debe existir antes que sus canales (FK)
        canales = [ChannelState(t, DEMO_TOTAL / 2, {1, 2}) for t in ("FACEBOOK", "INSTAGRAM")]
        run = simular(
            canales=canales,
            total=DEMO_TOTAL,
            moneda="PEN",
            inicio=inicio,
            fin=fin,
            textos=DEMO_TEXTOS,
        )
        for t in ("FACEBOOK", "INSTAGRAM"):
            ch = Channel(
                id=uuid4(),
                plan_id=plan.id,
                tipo_canal=t,
                objetivo="LEADS",
                budget_type="LIFETIME",
                presupuesto_asignado=run.totales_finales[t].quantize(CENT),
                alcance_estimado=None,
                created_at=now,
                updated_at=now,
            )
            await self._plans.add_channel(ch)
            plan.channels.append(ch)
        await self._plans.commit()

        await self._repo.upsert_insights(ctx.org_id, plan.id, run.rows, "SIMULADA")
        decisiones: list[AgentDecision] = []
        for fecha, res in run.ciclos:
            decisiones += _decisiones(
                plan, res.decisiones, "SIMULADA", fecha, {"PAUSAR_VARIANTE", "REDISTRIBUIR"}
            )
        ultimo = inicio + timedelta(days=len({r.fecha for r in run.rows}) - 1)
        decisiones += _decisiones(
            plan,
            [Decision("APRENDIZAJE", _texto_aprendizaje(run.aprendizaje), run.aprendizaje)],
            "SIMULADA",
            ultimo,
            set(),
        )
        await self._repo.add_decisions(decisiones)
        await self._repo.commit()
        return plan, True
