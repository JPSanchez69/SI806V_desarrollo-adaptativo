"""Público real de Meta, autocrítica del agente y uso del público al lanzar."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.modules.ai.agent import ProposalAgent
from app.modules.ai.critic import reglas
from app.modules.ai.llm import LlmResult
from app.modules.ai.proposal import Propuesta
from app.modules.meta.launch import LaunchCampaignHandler
from app.modules.meta.mapping import build_adset_params, targeting_for
from app.modules.plans.domain import Channel, Plan
from app.shared.events import CAMPAIGN_LAUNCH_REQUESTED, DomainEvent
from tests.fakes import FakeLlm, FakeMetaAds, FakeMetaCampaignRepository

NOW = datetime(2026, 11, 12, tzinfo=UTC)


def _plan(total="600") -> Plan:
    return Plan(
        uuid4(),
        uuid4(),
        "Navidad",
        "LEADS",
        Decimal(total),
        "PEN",
        date(2026, 12, 1),
        date(2026, 12, 24),
        "OPTIMIZADO",
        "Pollería",
        None,
        NOW,
        NOW,
    )


PUBLICO = {
    "edad_min": 22,
    "edad_max": 45,
    "ubicaciones": ["Los Olivos"],
    "meta_ubicaciones": [{"key": "2690391", "name": "Los Olivos", "tipo": "subcity"}],
    "meta_intereses": [{"id": "6003107902433", "name": "Comida rápida"}],
}


TEXTO_OK = (
    "¿Antojo de pollo a la brasa? En Los Olivos lo preparamos al carbón como en "
    "casa. Pide hoy y recíbelo calientito en tu puerta en 30 minutos."
)


def _canal(tipo="INSTAGRAM", objetivo="LEADS", pct=60, textos=(TEXTO_OK,)) -> dict:
    return {
        "tipo_canal": tipo,
        "objetivo": objetivo,
        "porcentaje": pct,
        "justificacion": "x",
        "textos": list(textos),
        "titular": "Pollo a la brasa",
        "descripcion": "Delivery en Los Olivos",
    }


def _prop(canales=None, publico=None) -> dict:
    return {
        "resumen": "r",
        "canales": canales or [_canal(), _canal("FACEBOOK", pct=40)],
        "publico": publico or PUBLICO,
    }


# ---------------- Mapeo a Meta ----------------


def test_targeting_con_claves_reales():
    t = targeting_for(PUBLICO, "PE")
    assert t["geo_locations"] == {"subcities": [{"key": "2690391"}]}
    assert (t["age_min"], t["age_max"]) == (22, 45)
    assert t["flexible_spec"][0]["interests"][0]["id"] == "6003107902433"


def test_targeting_sin_claves_usa_pais():
    t = targeting_for({"edad_min": 25, "edad_max": 50, "meta_ubicaciones": []}, "PE")
    assert t["geo_locations"] == {"countries": ["PE"]}
    assert t["age_min"] == 25


def test_adset_usa_publico_y_ubicaciones_del_canal():
    plan = _plan()
    ch = Channel(uuid4(), plan.id, "INSTAGRAM", "LEADS", "LIFETIME", Decimal("300"), None, NOW, NOW)
    params = build_adset_params(plan, ch, "c1", page_id="9", country="PE", now=NOW, publico=PUBLICO)
    t = params["targeting"]
    assert t["geo_locations"] == {"subcities": [{"key": "2690391"}]}
    assert t["publisher_platforms"] == ["instagram"]


def test_cta_por_canal():
    # WhatsApp ya no es canal: una propuesta antigua con WHATSAPP lo descarta.
    p = Propuesta.model_validate(_prop([_canal("WHATSAPP", pct=50), _canal("FACEBOOK", pct=50)]))
    assert [c.tipo_canal for c in p.canales] == ["FACEBOOK"]
    p = Propuesta.model_validate(_prop([_canal("FACEBOOK", pct=100)]))
    assert p.canales[0].cta == "LEARN_MORE"
    # El botón "Enviar WhatsApp" de Meta exige WhatsApp Business: se usa Contáctanos → wa.me.
    raw = _prop([_canal("INSTAGRAM", pct=100)])
    raw["canales"][0]["cta"] = "WHATSAPP_MESSAGE"
    assert Propuesta.model_validate(raw).canales[0].cta == "CONTACT_US"


# ---------------- Reglas del crítico ----------------


def test_reglas_detectan_problemas_graves():
    plan = _plan(total="100")  # 24 días → canal al 40% = 1.67/día < 5
    p = Propuesta.model_validate(
        _prop(
            [
                _canal(
                    "INSTAGRAM",
                    objetivo="ALCANCE",
                    pct=60,
                    textos=("Garantizado el mejor del Perú",),
                ),
                _canal("FACEBOOK", pct=40, textos=("Hoy 30% de descuento",)),
            ]
        )
    )
    graves, _ = reglas(p, plan, contexto="Pollería familiar")
    texto = " ".join(graves)
    assert "mínimo" in texto
    assert "promesa" in texto
    assert "precio/descuento" in texto


def test_precio_permitido_si_el_negocio_lo_dio():
    p = Propuesta.model_validate(
        _prop(
            [
                _canal(
                    pct=100,
                    textos=(
                        "Solo este diciembre: 30% de descuento en tu pollo a la brasa familiar. "
                        "Prepáralo para la reunión con los tuyos y pide hoy desde Los Olivos.",
                    ),
                )
            ]
        )
    )
    graves, _ = reglas(p, _plan(), contexto="Promoción: 30% de descuento en diciembre")
    assert not graves


# ---------------- Agente: herramientas, anti-alucinación y autocrítica ----------------


class FakeMetaSearch:
    async def search_geo(self, q, country):
        return [{"key": "2690391", "name": "Los Olivos", "tipo": "subcity", "region": "Lima"}]

    async def search_interests(self, q):
        return [{"id": "6003107902433", "name": "Comida rápida", "audiencia": 1000000}]

    async def delivery_estimate(self, ad_account, targeting, goal):
        assert targeting["geo_locations"] == {"subcities": [{"key": "2690391"}]}
        return {"audiencia_min": 150000, "audiencia_max": 180000, "listo": True}


def _fc(name, args) -> LlmResult:
    return LlmResult(parts=[{"functionCall": {"name": name, "args": args}}], input_tokens=100)


def _txt(data) -> LlmResult:
    return LlmResult(parts=[{"text": json.dumps(data)}], input_tokens=200, output_tokens=80)


async def test_agente_usa_meta_filtra_claves_inventadas_y_aprueba():
    propuesta = _prop(
        publico={
            **PUBLICO,
            "meta_ubicaciones": [
                {"key": "2690391", "name": "Los Olivos", "tipo": "subcity"},
                {"key": "999", "name": "Inventada", "tipo": "city"},  # no vino de la herramienta
            ],
            "meta_intereses": [{"id": "6003107902433", "name": "Comida rápida"}],
        }
    )
    llm = FakeLlm(
        [
            _fc("buscar_ubicacion_meta", {"consulta": "Los Olivos"}),
            _fc("buscar_intereses_meta", {"consulta": "comida rápida"}),
            _fc(
                "estimar_alcance_meta",
                {
                    "claves_ubicacion": ["2690391"],
                    "ids_intereses": ["6003107902433"],
                    "edad_min": 22,
                    "edad_max": 45,
                },
            ),
            LlmResult(parts=[{"text": "listo"}]),
            _txt(propuesta),
            _txt({"puntaje": 8.6, "problemas": []}),
        ]
    )
    agent = ProposalAgent(llm, _plan(), None, "Don Pepe", meta=FakeMetaSearch(), ad_account="act_1")
    out = await agent.run()
    keys = [u.key for u in out.propuesta.publico.meta_ubicaciones]
    assert keys == ["2690391"]  # "999" descartada
    assert out.tools_used[:3] == [
        "buscar_ubicacion_meta",
        "buscar_intereses_meta",
        "estimar_alcance_meta",
    ]
    assert out.propuesta.calidad["aprobada"] is True
    assert out.propuesta.calidad["iteraciones"] == 0


async def test_autocritica_corrige_y_respeta_el_tope():
    mala = _prop([_canal(pct=100, textos=("Garantizado: el mejor del Perú",))])
    buena_texto = (
        "El sabor de Los Olivos, al carbón y en tu mesa: pollo jugoso, papas "
        "crocantes y cremas de la casa. Pídelo hoy y compártelo en familia."
    )
    buena = _prop([_canal(pct=100, textos=(buena_texto,))])
    llm = FakeLlm(
        [
            LlmResult(parts=[{"text": "ok"}]),
            _txt(mala),
            _txt({"puntaje": 9, "problemas": []}),  # el crítico LLM aprueba, pero la regla dura no
            _txt(buena),  # corrección
            _txt({"puntaje": 8, "problemas": []}),
        ]
    )
    out = await ProposalAgent(llm, _plan(), None, "Don Pepe").run()
    assert out.propuesta.canales[0].textos == [buena_texto]
    assert out.propuesta.calidad["iteraciones"] == 1
    assert "Corrige" in llm.requests[3]["text"]  # se envió la lista de problemas


async def test_autocritica_no_itera_infinito():
    mala = _prop([_canal(pct=100, textos=("Garantizado 100%",))])
    llm = FakeLlm(
        [LlmResult(parts=[{"text": "ok"}])]
        + [_txt(mala), _txt({"puntaje": 3, "problemas": ["mal"]})] * 3
    )
    out = await ProposalAgent(llm, _plan(), None, "Don Pepe").run()
    assert out.propuesta.calidad["aprobada"] is False
    assert out.propuesta.calidad["iteraciones"] == 2  # MAX_ITERACIONES
    assert out.propuesta.calidad["pendientes"]


# ---------------- Lanzamiento con el público aplicado ----------------


@pytest.fixture
def handler_env(plan_repo, settings):
    async def _setup(publico):
        p = _plan()
        p.channels = [
            Channel(uuid4(), p.id, "FACEBOOK", "LEADS", "LIFETIME", Decimal("600"), None, NOW, NOW)
        ]
        await plan_repo.add(p)
        ads = FakeMetaAds()
        h = LaunchCampaignHandler(
            plan_repo, FakeMetaCampaignRepository(), ads, settings, publico=publico
        )
        return p, ads, h

    return _setup


async def test_lanzamiento_usa_publico_de_la_propuesta(handler_env):
    p, ads, h = await handler_env(PUBLICO)
    await h.handle(DomainEvent(p.organization_id, p.id, CAMPAIGN_LAUNCH_REQUESTED))
    assert ads.adsets[0]["targeting"]["geo_locations"] == {"subcities": [{"key": "2690391"}]}
    assert ads.adsets[0]["targeting"]["age_min"] == 22


def test_superlativo_resta_y_coherencia_con_diagnostico():
    p = Propuesta.model_validate(_prop([_canal(pct=100, textos=("El mejor pollo de Lima",))]))
    graves, leves = reglas(
        p, _plan(), contexto="Diagnóstico previo: etapa CRECIMIENTO, objetivo de marketing MENSAJES"
    )
    assert any("superlativo" in x for x in leves)
    # MENSAJES sin botón de contacto: sugerencia leve (ya no exige un canal WhatsApp).
    assert any("CONTACT_US" in x for x in leves)
    assert not any("WHATSAPP" in x for x in graves)


def test_textos_cortos_son_graves_y_genericos_se_marcan():
    p = Propuesta.model_validate(_prop([_canal(pct=100, textos=("Pide tu pollo hoy",))]))
    graves, _ = reglas(p, _plan(), contexto="Pollería familiar")
    assert any("texto muy corto" in g for g in graves)
    iguales = Propuesta.model_validate(
        _prop([_canal(pct=100, textos=(TEXTO_OK, TEXTO_OK + " Te esperamos."))])
    )
    _, leves = reglas(iguales, _plan(), contexto="Pollería familiar")
    assert any("ángulos distintos" in x for x in leves)


def test_descripcion_se_recorta_y_llega_al_creativo():
    from app.modules.creatives.service import anuncios_desde_propuesta

    raw = _prop([_canal(pct=100)])
    raw["canales"][0]["descripcion"] = "Delivery en Los Olivos y alrededores"
    p = Propuesta.model_validate(raw)
    assert len(p.canales[0].descripcion) <= 30
    ad = anuncios_desde_propuesta(p.model_dump(), ["INSTAGRAM"])[0]
    assert ad.descripcion == p.canales[0].descripcion


def test_faltas_de_tilde_son_graves():
    texto = (
        "Disena tu cartera unica con accesorios a tu gusto y recibela en tu casa. Delivery "
        "rapido en Villa El Salvador. Escribenos y te atendemos aqui mismo."
    )
    p = Propuesta.model_validate(_prop([_canal(pct=100, textos=(texto,))]))
    graves, _ = reglas(p, _plan(), contexto="Carteras personalizadas")
    assert any("faltan tildes" in g for g in graves)
    bien = Propuesta.model_validate(_prop([_canal(pct=100)]))  # TEXTO_OK con tildes y "diseño"
    graves_ok, _ = reglas(bien, _plan(), contexto="Pollería")
    assert not any("tildes" in g for g in graves_ok)


async def test_estado_real_de_meta_por_lotes():
    import httpx

    from app.modules.meta.graph import MetaGraphClient

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.method == "POST" and b"batch=" in req.content  # Batch API, no ?ids=
        return httpx.Response(
            200,
            json=[
                {"code": 200, "body": '{"effective_status":"PAUSED","id":"1"}'},
                {"code": 400, "body": '{"error":{"message":"x"}}'},
            ],
        )

    c = MetaGraphClient(
        "t", "v27.0", http=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    assert await c.effective_statuses(["1", "2"]) == {"1": "PAUSED"}
