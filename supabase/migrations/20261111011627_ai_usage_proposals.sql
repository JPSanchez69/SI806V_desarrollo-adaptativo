-- Registro de consumo de IA (dashboard de uso: llamadas, tokens, costo, latencia).
create table public.ai_usage (
  id              uuid primary key default gen_random_uuid(),
  organization_id uuid not null references public.organizations(id) on delete cascade,
  user_id         uuid references auth.users(id) on delete set null,
  plan_id         uuid references public.plans(id) on delete set null,
  feature         text not null,
  model           text not null,
  status          text not null check (status in ('OK', 'FALLBACK', 'CACHE', 'ERROR')),
  llm_calls       integer not null default 0 check (llm_calls >= 0),
  input_tokens    integer not null default 0 check (input_tokens >= 0),
  output_tokens   integer not null default 0 check (output_tokens >= 0),
  cost_usd        numeric(12, 6) not null default 0 check (cost_usd >= 0),
  latency_ms      integer not null default 0 check (latency_ms >= 0),
  error           text,
  created_at      timestamptz not null default now()
);
create index ai_usage_org_created_idx on public.ai_usage(organization_id, created_at desc);
create index ai_usage_user_idx on public.ai_usage(user_id);
create index ai_usage_plan_idx on public.ai_usage(plan_id);

-- Propuestas generadas por el agente (caché por hash de entrada y trazabilidad).
create table public.ai_proposals (
  id              uuid primary key default gen_random_uuid(),
  organization_id uuid not null references public.organizations(id) on delete cascade,
  plan_id         uuid not null references public.plans(id) on delete cascade,
  input_hash      text not null,
  input           jsonb not null,
  output          jsonb not null,
  source          text not null check (source in ('IA', 'PLANTILLA')),
  model           text not null,
  created_by      uuid references auth.users(id) on delete set null,
  created_at      timestamptz not null default now(),
  applied_at      timestamptz
);
create index ai_proposals_plan_idx on public.ai_proposals(plan_id, created_at desc);
create index ai_proposals_hash_idx on public.ai_proposals(input_hash, created_at desc);
create index ai_proposals_org_idx on public.ai_proposals(organization_id);
create index ai_proposals_created_by_idx on public.ai_proposals(created_by);

alter table public.ai_usage enable row level security;
alter table public.ai_proposals enable row level security;

create policy "ai_usage: miembros leen" on public.ai_usage
  for select to authenticated using (private.is_member(organization_id));
create policy "ai_proposals: miembros leen" on public.ai_proposals
  for select to authenticated using (private.is_member(organization_id));
