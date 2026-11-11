-- Perfil del negocio: memoria de largo plazo del agente (una fila por organización, versionada).
create table public.business_profiles (
  organization_id uuid primary key references public.organizations(id) on delete cascade,
  data            jsonb not null default '{}'::jsonb,
  completeness    numeric(4, 3) not null default 0 check (completeness between 0 and 1),
  version         integer not null default 1 check (version >= 1),
  updated_by      uuid references auth.users(id) on delete set null,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);
create index business_profiles_updated_by_idx on public.business_profiles(updated_by);
create trigger business_profiles_updated_at before update on public.business_profiles
  for each row execute function private.set_updated_at();

-- Sesiones de entrevista/diagnóstico del agente (estado + conversación + diagnóstico).
create table public.agent_sessions (
  id               uuid primary key default gen_random_uuid(),
  organization_id  uuid not null references public.organizations(id) on delete cascade,
  plan_id          uuid references public.plans(id) on delete set null,
  state            text not null default 'DESCUBRIR'
                     check (state in ('DESCUBRIR', 'DIAGNOSTICADO', 'CERRADA')),
  messages         jsonb not null default '[]'::jsonb,
  asked            jsonb not null default '[]'::jsonb,
  pending_question jsonb,
  diagnosis        jsonb,
  created_by       uuid references auth.users(id) on delete set null,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now()
);
create index agent_sessions_org_created_idx on public.agent_sessions(organization_id, created_at desc);
create index agent_sessions_plan_idx on public.agent_sessions(plan_id);
create index agent_sessions_created_by_idx on public.agent_sessions(created_by);
create trigger agent_sessions_updated_at before update on public.agent_sessions
  for each row execute function private.set_updated_at();

alter table public.business_profiles enable row level security;
alter table public.agent_sessions enable row level security;

create policy "business_profiles: miembros leen" on public.business_profiles
  for select to authenticated using (private.is_member(organization_id));
create policy "agent_sessions: miembros leen" on public.agent_sessions
  for select to authenticated using (private.is_member(organization_id));
