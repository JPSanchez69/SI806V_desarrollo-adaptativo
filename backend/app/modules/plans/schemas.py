from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.modules.plans.domain import Channel, OptimizationRun, Plan
from app.shared.types import BudgetType, Currency, MoneyIn, MoneyOut, Objetivo, TipoCanal

EstadoPlan = Literal[
    "BORRADOR", "OPTIMIZADO", "LISTO", "LANZADO", "ACTIVO", "PAUSADO", "FINALIZADO"
]


# ---------- Entrada ----------


class PlanIn(BaseModel):
    """Body de POST y PUT /planes. Errores de forma → 400 (handler global)."""

    nombre: str = Field(min_length=1, max_length=120)
    objetivo: Objetivo
    presupuesto_total: MoneyIn = Field(gt=0)
    moneda: Currency | None = None  # por defecto, la moneda de la organización
    fecha_inicio: date
    fecha_fin: date
    descripcion_negocio: str | None = Field(default=None, max_length=2000)

    @field_validator("nombre")
    @classmethod
    def _strip(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("no puede estar vacío")
        return v.strip()

    @model_validator(mode="after")
    def _fechas(self) -> "PlanIn":
        if self.fecha_fin < self.fecha_inicio:
            raise ValueError("fecha_fin no puede ser anterior a fecha_inicio")
        return self


class ChannelIn(BaseModel):
    tipo_canal: TipoCanal
    objetivo: Objetivo | None = None  # por defecto, el objetivo del plan
    budget_type: BudgetType = "LIFETIME"
    presupuesto_asignado: MoneyIn = Field(ge=0)
    alcance_estimado: int | None = Field(default=None, ge=0)


class ChannelUpdate(BaseModel):
    objetivo: Objetivo | None = None
    budget_type: BudgetType | None = None
    presupuesto_asignado: MoneyIn | None = Field(default=None, ge=0)
    alcance_estimado: int | None = Field(default=None, ge=0)


class OptimizeIn(BaseModel):
    modo: Literal["SIMULACION", "APLICAR"] = "APLICAR"

    @field_validator("modo", mode="before")
    @classmethod
    def _upper(cls, v: object) -> object:
        return v.upper() if isinstance(v, str) else v


# ---------- Salida ----------


class ChannelOut(BaseModel):
    id: UUID
    tipo_canal: str
    objetivo: str
    budget_type: str
    presupuesto_asignado: MoneyOut
    alcance_estimado: int | None

    @classmethod
    def of(cls, c: Channel) -> "ChannelOut":
        return cls(
            id=c.id,
            tipo_canal=c.tipo_canal,
            objetivo=c.objetivo,
            budget_type=c.budget_type,
            presupuesto_asignado=c.presupuesto_asignado,
            alcance_estimado=c.alcance_estimado,
        )


class AllocationOut(BaseModel):
    tipo_canal: str
    objetivo: str
    antes: MoneyOut
    despues: MoneyOut
    porcentaje: float
    alcance_estimado: int | None


class OptimizationOut(BaseModel):
    id: UUID
    modo: str
    algoritmo: str
    explicacion: str
    asignaciones: list[AllocationOut]
    created_at: datetime

    @classmethod
    def of(cls, run: OptimizationRun) -> "OptimizationOut":
        return cls(
            id=run.id,
            modo=run.mode,
            algoritmo=run.algorithm,
            explicacion=run.explanation,
            asignaciones=[
                AllocationOut(
                    tipo_canal=a["tipo_canal"],
                    objetivo=a["objetivo"],
                    antes=Decimal(a["antes"]),
                    despues=Decimal(a["despues"]),
                    porcentaje=a["porcentaje"],
                    alcance_estimado=a["alcance_estimado"],
                )
                for a in run.output.get("asignaciones", [])
            ],
            created_at=run.created_at,
        )


class PlanSummaryOut(BaseModel):
    id: UUID
    nombre: str
    objetivo: str
    presupuesto_total: MoneyOut
    presupuesto_asignado: MoneyOut
    presupuesto_disponible: MoneyOut
    moneda: str
    fecha_inicio: date
    fecha_fin: date
    estado: str
    total_canales: int
    es_demo: bool = False  # "Simulación": solo para explicar el ciclo adaptativo
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, p: Plan) -> "PlanSummaryOut":
        return cls(
            id=p.id,
            nombre=p.nombre,
            objetivo=p.objetivo,
            presupuesto_total=p.presupuesto_total,
            presupuesto_asignado=p.presupuesto_asignado,
            presupuesto_disponible=p.presupuesto_disponible,
            moneda=p.moneda,
            fecha_inicio=p.fecha_inicio,
            fecha_fin=p.fecha_fin,
            estado=p.estado,
            total_canales=len(p.channels),
            es_demo=p.es_demo,
            created_at=p.created_at,
            updated_at=p.updated_at,
        )


class PlanOut(PlanSummaryOut):
    descripcion_negocio: str | None
    canales: list[ChannelOut]
    ultima_optimizacion: OptimizationOut | None = None

    @classmethod
    def full(cls, p: Plan, last_run: OptimizationRun | None = None) -> "PlanOut":
        return cls(
            **PlanSummaryOut.of(p).model_dump(),
            descripcion_negocio=p.descripcion_negocio,
            canales=[ChannelOut.of(c) for c in p.channels],
            ultima_optimizacion=OptimizationOut.of(last_run) if last_run else None,
        )


class PlanPage(BaseModel):
    items: list[PlanSummaryOut]
    total: int
    page: int
    size: int


class OptimizeOut(BaseModel):
    plan: PlanOut
    optimizacion: OptimizationOut
