-- Landings por intención (organización + oferta + objetivo) y contactos (leads).

create table public.landing_pages (
  id              uuid primary key default gen_random_uuid(),
  organization_id uuid not null references public.organizations(id) on delete cascade,
  intent_key      text not null,
  slug            text not null unique check (slug ~ '^[a-z0-9][a-z0-9-]{2,80}$'),
  objetivo        text not null check (objetivo in ('VENTAS', 'LEADS', 'RECONOCIMIENTO')),
  oferta          text not null,
  version         integer not null default 1 check (version >= 1),
  estado          text not null default 'GENERATING'
                    check (estado in ('GENERATING', 'PUBLISHED', 'FAILED')),
  url             text,
  contenido       jsonb not null default '{}'::jsonb,
  last_error      text,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  constraint landing_pages_intent_uq unique (organization_id, intent_key)
);
create trigger landing_pages_updated_at before update on public.landing_pages
  for each row execute function private.set_updated_at();

alter table public.landing_pages enable row level security;
create policy "landing_pages: miembros leen" on public.landing_pages
  for select to authenticated using (private.is_member(organization_id));

create table public.leads (
  id              uuid primary key default gen_random_uuid(),
  organization_id uuid not null references public.organizations(id) on delete cascade,
  landing_id      uuid not null references public.landing_pages(id) on delete cascade,
  plan_id         uuid references public.plans(id) on delete set null,
  nombre          text not null check (char_length(nombre) between 1 and 120),
  telefono        text not null check (char_length(telefono) between 6 and 20),
  mensaje         text check (char_length(mensaje) <= 500),
  utm_source      text,
  utm_campaign    text,
  utm_content     text,
  created_at      timestamptz not null default now()
);
create index leads_org_idx on public.leads(organization_id, created_at desc);
create index leads_landing_idx on public.leads(landing_id);
create index leads_plan_idx on public.leads(plan_id, utm_content);

alter table public.leads enable row level security;
create policy "leads: miembros leen" on public.leads
  for select to authenticated using (private.is_member(organization_id));

-- El creativo del plan puede apuntar a una landing de AdaptAds; la foto también se guarda
-- en R2 para que la landing no dependa de URLs de Meta que expiran.
alter table public.plan_creatives drop constraint if exists plan_creatives_destino_tipo_check;
alter table public.plan_creatives add constraint plan_creatives_destino_tipo_check
  check (destino_tipo in ('WHATSAPP', 'WEB', 'LANDING'));
alter table public.plan_creatives add column landing_id uuid
  references public.landing_pages(id) on delete set null;
alter table public.plan_creatives add column image_public_url text;
create index plan_creatives_landing_idx on public.plan_creatives(landing_id);
