-- Creativo del plan: imagen subida a Meta + destino del clic (una imagen por plan en esta versión).
create table public.plan_creatives (
  id              uuid primary key default gen_random_uuid(),
  plan_id         uuid not null unique references public.plans(id) on delete cascade,
  organization_id uuid not null references public.organizations(id) on delete cascade,
  image_hash      text,
  image_url       text,
  destino_tipo    text not null default 'WHATSAPP' check (destino_tipo in ('WHATSAPP', 'WEB')),
  destino_url     text,
  created_by      uuid references auth.users(id) on delete set null,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);
create index plan_creatives_org_idx on public.plan_creatives(organization_id);
create index plan_creatives_created_by_idx on public.plan_creatives(created_by);
create trigger plan_creatives_updated_at before update on public.plan_creatives
  for each row execute function private.set_updated_at();

alter table public.plan_creatives enable row level security;
create policy "plan_creatives: miembros leen" on public.plan_creatives
  for select to authenticated using (private.is_member(organization_id));

-- Anuncios creados por canal (una variante de texto = un creativo + un anuncio).
alter table public.meta_campaigns add column meta_ads jsonb not null default '[]'::jsonb;
