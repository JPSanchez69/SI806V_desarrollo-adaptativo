from decimal import Decimal

import pytest

from app.core.errors import BusinessRuleError
from app.modules.optimization.engine import ChannelInput, optimize_rules_v1

W = {"FACEBOOK": 0.4, "INSTAGRAM": 0.4, "WHATSAPP": 0.2}


def _run(
    total, dias=10, canales=("FACEBOOK", "INSTAGRAM", "WHATSAPP"), objetivo="LEADS", weights=W
):
    return optimize_rules_v1(
        total=Decimal(total),
        moneda="PEN",
        dias=dias,
        channels=[ChannelInput(c, objetivo, Decimal("0")) for c in canales],
        industry_code="generica",
        industry_weights=weights,
    )


@pytest.mark.parametrize("total", ["150.00", "333.33", "1000.01", "999999.99"])
def test_suma_exacta_al_total(total):
    res = _run(total)
    assert sum(a.despues for a in res.allocations) == Decimal(total)


def test_respeta_minimo_diario_por_canal():
    # 10 días × S/5 = S/50 mínimo por canal; WhatsApp con peso bajo debe subir al mínimo.
    res = _run("160.00", weights={"FACEBOOK": 0.6, "INSTAGRAM": 0.38, "WHATSAPP": 0.02})
    by = {a.tipo_canal: a.despues for a in res.allocations}
    assert all(v >= Decimal("50.00") for v in by.values())
    assert sum(by.values()) == Decimal("160.00")


def test_objetivo_alcance_reduce_whatsapp():
    leads = {a.tipo_canal: a.despues for a in _run("1000", objetivo="LEADS").allocations}
    alcance = {a.tipo_canal: a.despues for a in _run("1000", objetivo="ALCANCE").allocations}
    assert alcance["WHATSAPP"] < leads["WHATSAPP"]


def test_sin_canales_422():
    with pytest.raises(BusinessRuleError) as e:
        _run("100", canales=())
    assert e.value.extra["rule"] == "NO_CHANNELS"


def test_presupuesto_insuficiente():
    with pytest.raises(BusinessRuleError) as e:
        _run("100", dias=10)  # mínimo 3 × 50 = 150
    assert e.value.extra["rule"] == "INSUFFICIENT_BUDGET"


def test_deterministico_y_explicable():
    a, b = _run("500"), _run("500")
    assert a.allocations == b.allocations
    assert "FACEBOOK" in a.explanation and "%" in a.explanation
