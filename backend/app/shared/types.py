from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, PlainSerializer

Objetivo = Literal["TRAFICO", "LEADS", "CONVERSIONES", "ALCANCE"]
TipoCanal = Literal["FACEBOOK", "INSTAGRAM", "WHATSAPP"]
BudgetType = Literal["DAILY", "LIFETIME"]
Rol = Literal["OWNER", "EDITOR", "VIEWER"]

# Montos: entrada con 2 decimales; salida JSON como número (más cómodo en Flutter).
MoneyIn = Annotated[Decimal, Field(max_digits=12, decimal_places=2)]
MoneyOut = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


def utcnow() -> datetime:
    return datetime.now(UTC)
