-- Datos de la campaña que pide el asistente al crear un plan (presupuesto, duración).
alter table public.agent_sessions add column campana jsonb not null default '{}'::jsonb;
