"""Entidades y reglas del plan de marketing (PlanMarketing / CanalMeta del documento base)."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core.errors import BusinessRuleError, InvalidStateError

# Estados en los que el plan aún se puede editar u optimizar (ver máquina de estados, doc 04).
EDITABLE_STATES = frozenset({"BORRADOR", "OPTIMIZADO"})


@dataclass
class Channel:
    id: UUID
    plan_id: UUID
    tipo_canal: str
    objetivo: str
    budget_type: str
    presupuesto_asignado: Decimal
    alcance_estimado: int | None
    created_at: datetime
    updated_at: datetime


@dataclass
class Plan:
    id: UUID
    organization_id: UUID
    nombre: str
    objetivo: str
    presupuesto_total: Decimal
    moneda: str
    fecha_inicio: date
    fecha_fin: date
    estado: str
    descripcion_negocio: str | None
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None
    channels: list[Channel] = field(default_factory=list)
    es_demo: bool = False  # campaña de demostración: simulada, nunca se publica en Meta

    @property
    def presupuesto_asignado(self) -> Decimal:
        return sum((c.presupuesto_asignado for c in self.channels), Decimal("0"))

    @property
    def presupuesto_disponible(self) -> Decimal:
        return self.presupuesto_total - self.presupuesto_asignado

    @property
    def dias(self) -> int:
        return (self.fecha_fin - self.fecha_inicio).days + 1

    def channel(self, channel_id: UUID) -> Channel | None:
        return next((c for c in self.channels if c.id == channel_id), None)

    def ensure_editable(self) -> None:
        if self.estado not in EDITABLE_STATES:
            raise InvalidStateError(f"El plan está en estado {self.estado} y no se puede modificar")

    def ensure_budget(
        self,
        total: Decimal | None = None,
        replacing: UUID | None = None,
        new_amount: Decimal = Decimal("0"),
    ) -> None:
        """Regla financiera: Σ canales ≤ presupuesto_total (422 BUDGET_EXCEEDED)."""
        total = self.presupuesto_total if total is None else total
        others = sum(
            (c.presupuesto_asignado for c in self.channels if c.id != replacing), Decimal("0")
        )
        if others + new_amount > total:
            raise BusinessRuleError(
                "BUDGET_EXCEEDED",
                f"La suma de canales ({others + new_amount}) supera el presupuesto total ({total})",
            )

    def invalidate_optimization(self) -> None:
        """Cambiar montos invalida la última optimización aplicada."""
        if self.estado == "OPTIMIZADO":
            self.estado = "BORRADOR"


@dataclass
class OptimizationRun:
    id: UUID
    plan_id: UUID
    mode: str  # SIMULACION | APLICAR
    algorithm: str
    input: dict[str, Any]
    output: dict[str, Any]
    explanation: str
    created_by: UUID | None
    created_at: datetime
