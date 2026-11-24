-- Imágenes generadas con IA: candidatas por plan (URL pública en R2, puntaje del crítico).
alter table public.plan_creatives
  add column ia_candidatas jsonb not null default '[]'::jsonb;
