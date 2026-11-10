-- Outbox de eventos de dominio (procesados por el servicio worker vía Cloud Tasks).
create table public.domain_events (
  id              uuid primary key default gen_random_uuid(),
  organization_id uuid not null references public.organizations(id) on delete cascade,
  aggregate_id    uuid not null,
  type            text not null,
  payload         jsonb not null default '{}'::jsonb,
  status          text not null default 'PENDING'
                    check (status in ('PENDING', 'DISPATCHED', 'DONE', 'FAILED')),
  attempts        integer not null default 0,
  last_error      text,
  created_at      timestamptz not null default now(),
  dispatched_at   timestamptz,
  processed_at    timestamptz
);
-- Barrido de pendientes (Scheduler) y búsqueda por organización.
create index domain_events_pending_idx on public.domain_events(created_at)
  where status in ('PENDING', 'DISPATCHED');
create index domain_events_org_idx on public.domain_events(organization_id);
-- Un solo evento en vuelo por (tipo, agregado): evita lanzar dos veces la misma campaña.
create unique index domain_events_inflight_uq on public.domain_events(type, aggregate_id)
  where status in ('PENDING', 'DISPATCHED');

alter table public.domain_events enable row level security;
-- Sin políticas: solo el backend (rol de servicio) accede.

-- Estructura creada en Meta por canal (campaña compartida por plan + ad set por canal).
create table public.meta_campaigns (
  id               uuid primary key default gen_random_uuid(),
  plan_id          uuid not null references public.plans(id) on delete cascade,
  channel_id       uuid not null unique references public.plan_channels(id) on delete cascade,
  meta_campaign_id text,
  meta_adset_id    text,
  meta_creative_id text,
  meta_ad_id       text,
  status           text not null default 'DRAFT' check (status in (
                     'DRAFT', 'PENDING_REVIEW', 'PAUSED', 'ACTIVE', 'REJECTED', 'ERROR')),
  last_error       text,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now()
);
create index meta_campaigns_plan_idx on public.meta_campaigns(plan_id);
create trigger meta_campaigns_updated_at before update on public.meta_campaigns
  for each row execute function private.set_updated_at();

alter table public.meta_campaigns enable row level security;
create policy "meta_campaigns: miembros leen" on public.meta_campaigns
  for select to authenticated
  using (exists (
    select 1 from public.plans p
    where p.id = plan_id and p.deleted_at is null and private.is_member(p.organization_id)
  ));
