-- =====================================================================
-- init_core: organizaciones, membresías, rubros, planes y canales.
-- Ver docs/04-modelo-datos.md. Las escrituras de negocio van SOLO por la API
-- (el backend); RLS aquí es defensa en profundidad para accesos directos.
-- =====================================================================

create extension if not exists pgcrypto;

-- Esquema privado: funciones auxiliares no expuestas por la Data API.
create schema if not exists private;
revoke all on schema private from public, anon, authenticated;

-- ---------------------------------------------------------------------
-- Utilidad: updated_at automático
-- ---------------------------------------------------------------------
create or replace function private.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

-- ---------------------------------------------------------------------
-- industries: el rubro es configuración, no código
-- ---------------------------------------------------------------------
create table public.industries (
  id               uuid primary key default gen_random_uuid(),
  code             text not null unique check (code ~ '^[a-z0-9_]+$'),
  name             text not null,
  landing_template text not null default 'generica',
  default_weights  jsonb not null default '{}'::jsonb,
  copy_prompt      text,
  created_at       timestamptz not null default now()
);

-- ---------------------------------------------------------------------
-- organizations: empresa, emprendedor o cliente de una agencia
-- ---------------------------------------------------------------------
create table public.organizations (
  id              uuid primary key default gen_random_uuid(),
  name            text not null check (length(trim(name)) > 0),
  industry_id     uuid references public.industries(id),
  currency        char(3) not null default 'PEN' check (currency ~ '^[A-Z]{3}$'),
  timezone        text not null default 'America/Lima',
  whatsapp_number text,
  logo_url        text,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);
create index organizations_industry_idx on public.organizations(industry_id);
create trigger organizations_updated_at before update on public.organizations
  for each row execute function private.set_updated_at();

-- ---------------------------------------------------------------------
-- memberships: usuario ↔ organización con rol
-- ---------------------------------------------------------------------
create table public.memberships (
  user_id         uuid not null references auth.users(id) on delete cascade,
  organization_id uuid not null references public.organizations(id) on delete cascade,
  role            text not null default 'OWNER' check (role in ('OWNER', 'EDITOR', 'VIEWER')),
  created_at      timestamptz not null default now(),
  primary key (user_id, organization_id)
);
create index memberships_org_idx on public.memberships(organization_id);

-- ---------------------------------------------------------------------
-- plans (PlanMarketing del documento base)
-- ---------------------------------------------------------------------
create table public.plans (
  id                  uuid primary key default gen_random_uuid(),
  organization_id     uuid not null references public.organizations(id) on delete cascade,
  nombre              text not null check (length(trim(nombre)) > 0),
  objetivo            text not null check (objetivo in ('TRAFICO', 'LEADS', 'CONVERSIONES', 'ALCANCE')),
  presupuesto_total   numeric(12, 2) not null check (presupuesto_total > 0),
  moneda              char(3) not null default 'PEN' check (moneda ~ '^[A-Z]{3}$'),
  fecha_inicio        date not null,
  fecha_fin           date not null,
  estado              text not null default 'BORRADOR' check (estado in (
                        'BORRADOR', 'OPTIMIZADO', 'LISTO', 'LANZADO',
                        'ACTIVO', 'PAUSADO', 'FINALIZADO')),
  descripcion_negocio text,
  created_by          uuid references auth.users(id) on delete set null,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  deleted_at          timestamptz,
  constraint plans_fechas_chk check (fecha_fin >= fecha_inicio)
);
create index plans_org_activos_idx on public.plans(organization_id, created_at desc)
  where deleted_at is null;
create index plans_created_by_idx on public.plans(created_by);
create trigger plans_updated_at before update on public.plans
  for each row execute function private.set_updated_at();

-- ---------------------------------------------------------------------
-- plan_channels (CanalMeta del documento base) — relación 1:N
-- ---------------------------------------------------------------------
create table public.plan_channels (
  id                   uuid primary key default gen_random_uuid(),
  plan_id              uuid not null references public.plans(id) on delete cascade,
  tipo_canal           text not null check (tipo_canal in ('FACEBOOK', 'INSTAGRAM', 'WHATSAPP')),
  objetivo             text not null check (objetivo in ('TRAFICO', 'LEADS', 'CONVERSIONES', 'ALCANCE')),
  budget_type          text not null default 'LIFETIME' check (budget_type in ('DAILY', 'LIFETIME')),
  presupuesto_asignado numeric(12, 2) not null check (presupuesto_asignado >= 0),
  alcance_estimado     integer check (alcance_estimado >= 0),
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now(),
  unique (plan_id, tipo_canal)
);
create trigger plan_channels_updated_at before update on public.plan_channels
  for each row execute function private.set_updated_at();

-- ---------------------------------------------------------------------
-- Regla financiera (respaldo en BD; la API la valida antes y responde 422):
-- Σ plan_channels.presupuesto_asignado ≤ plans.presupuesto_total
-- ---------------------------------------------------------------------
create or replace function private.check_plan_budget()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  v_plan_id uuid;
  v_total   numeric(12, 2);
  v_sum     numeric(12, 2);
begin
  v_plan_id := case when tg_table_name = 'plans' then new.id else new.plan_id end;

  select p.presupuesto_total into v_total from public.plans p where p.id = v_plan_id;
  select coalesce(sum(c.presupuesto_asignado), 0) into v_sum
    from public.plan_channels c where c.plan_id = v_plan_id;

  if v_sum > v_total then
    raise exception 'BUDGET_EXCEEDED: canales % > total %', v_sum, v_total
      using errcode = 'P0422';
  end if;
  return new;
end;
$$;

create constraint trigger plan_channels_budget_chk
  after insert or update of presupuesto_asignado, plan_id on public.plan_channels
  deferrable initially immediate
  for each row execute function private.check_plan_budget();

create constraint trigger plans_budget_chk
  after update of presupuesto_total on public.plans
  deferrable initially immediate
  for each row execute function private.check_plan_budget();

-- ---------------------------------------------------------------------
-- RLS
-- ---------------------------------------------------------------------
create or replace function private.is_member(p_org uuid)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1 from public.memberships m
    where m.organization_id = p_org and m.user_id = (select auth.uid())
  );
$$;
grant usage on schema private to authenticated;
grant execute on function private.is_member(uuid) to authenticated;

alter table public.industries    enable row level security;
alter table public.organizations enable row level security;
alter table public.memberships   enable row level security;
alter table public.plans         enable row level security;
alter table public.plan_channels enable row level security;

create policy "industries: lectura autenticados" on public.industries
  for select to authenticated using (true);

create policy "organizations: miembros leen" on public.organizations
  for select to authenticated using (private.is_member(id));

create policy "memberships: ver las propias" on public.memberships
  for select to authenticated using (user_id = (select auth.uid()));

create policy "plans: miembros leen activos" on public.plans
  for select to authenticated
  using (deleted_at is null and private.is_member(organization_id));

create policy "plan_channels: miembros leen" on public.plan_channels
  for select to authenticated
  using (exists (
    select 1 from public.plans p
    where p.id = plan_id and p.deleted_at is null and private.is_member(p.organization_id)
  ));

-- Sin políticas INSERT/UPDATE/DELETE: anon y authenticated no escriben directamente.

-- ---------------------------------------------------------------------
-- Datos semilla: rubros con pesos iniciales del optimizador (FB/IG/WA)
-- ---------------------------------------------------------------------
insert into public.industries (code, name, landing_template, default_weights) values
  ('generica',    'Genérico',             'generica',    '{"FACEBOOK":0.40,"INSTAGRAM":0.40,"WHATSAPP":0.20}'),
  ('restaurante', 'Restaurantes y comida','restaurante', '{"FACEBOOK":0.30,"INSTAGRAM":0.45,"WHATSAPP":0.25}'),
  ('servicios',   'Servicios profesionales','servicios', '{"FACEBOOK":0.45,"INSTAGRAM":0.25,"WHATSAPP":0.30}'),
  ('retail',      'Retail y tiendas',     'generica',    '{"FACEBOOK":0.35,"INSTAGRAM":0.45,"WHATSAPP":0.20}'),
  ('educacion',   'Educación y cursos',   'generica',    '{"FACEBOOK":0.50,"INSTAGRAM":0.30,"WHATSAPP":0.20}');
