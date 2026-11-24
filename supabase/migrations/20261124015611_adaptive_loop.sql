-- Ciclo adaptativo: métricas por anuncio, decisiones del agente y plan de demostración.

-- Plan de demostración: simulado, nunca se publica en Meta (una sola campaña de ejemplo).
alter table public.plans add column es_demo boolean not null default false;

-- Métricas diarias por anuncio (variante). fuente = REAL (Meta) | SIMULADA (solo planes demo).
create table public.ad_insights (
  id              uuid primary key default gen_random_uuid(),
  organization_id uuid not null references public.organizations(id) on delete cascade,
  plan_id         uuid not null references public.plans(id) on delete cascade,
  tipo_canal      text not null,
  variante        integer not null check (variante >= 1),
  ad_id           text,
  fecha           date not null,
  impresiones     integer not null default 0 check (impresiones >= 0),
  alcance         integer not null default 0 check (alcance >= 0),
  clics           integer not null default 0 check (clics >= 0),
  gasto           numeric(12, 2) not null default 0 check (gasto >= 0),
  resultados      integer not null default 0 check (resultados >= 0),
  fuente          text not null default 'REAL' check (fuente in ('REAL', 'SIMULADA')),
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  constraint ad_insights_dia_uq unique (plan_id, tipo_canal, variante, fecha, fuente)
);
create index ad_insights_org_idx on public.ad_insights(organization_id);
create trigger ad_insights_updated_at before update on public.ad_insights
  for each row execute function private.set_updated_at();

alter table public.ad_insights enable row level security;
create policy "ad_insights: miembros leen" on public.ad_insights
  for select to authenticated using (private.is_member(organization_id));

-- Decisiones del agente (redistribuir, pausar variante, predicción, aprendizaje) con su motivo.
create table public.agent_decisions (
  id              uuid primary key default gen_random_uuid(),
  organization_id uuid not null references public.organizations(id) on delete cascade,
  plan_id         uuid not null references public.plans(id) on delete cascade,
  tipo            text not null check (tipo in (
                    'REDISTRIBUIR', 'MANTENER', 'PAUSAR_VARIANTE', 'PREDICCION', 'APRENDIZAJE')),
  detalle         jsonb not null default '{}'::jsonb,
  motivo          text not null,
  aplicada        boolean not null default false,
  fuente          text not null default 'REAL' check (fuente in ('REAL', 'SIMULADA')),
  dia             date not null default current_date,
  created_at      timestamptz not null default now()
);
create index agent_decisions_plan_idx on public.agent_decisions(plan_id, created_at desc);
create index agent_decisions_org_idx on public.agent_decisions(organization_id);

alter table public.agent_decisions enable row level security;
create policy "agent_decisions: miembros leen" on public.agent_decisions
  for select to authenticated using (private.is_member(organization_id));
