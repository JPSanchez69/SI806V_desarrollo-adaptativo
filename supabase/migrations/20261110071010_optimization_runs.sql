-- Historial auditable del optimizador de presupuesto (núcleo adaptativo).
create table public.optimization_runs (
  id          uuid primary key default gen_random_uuid(),
  plan_id     uuid not null references public.plans(id) on delete cascade,
  mode        text not null check (mode in ('SIMULACION', 'APLICAR')),
  algorithm   text not null,
  input       jsonb not null,
  output      jsonb not null,
  explanation text not null,
  created_by  uuid references auth.users(id) on delete set null,
  created_at  timestamptz not null default now()
);
create index optimization_runs_plan_idx on public.optimization_runs(plan_id, created_at desc);
create index optimization_runs_created_by_idx on public.optimization_runs(created_by);

alter table public.optimization_runs enable row level security;

create policy "optimization_runs: miembros leen" on public.optimization_runs
  for select to authenticated
  using (exists (
    select 1 from public.plans p
    where p.id = plan_id and p.deleted_at is null and private.is_member(p.organization_id)
  ));
