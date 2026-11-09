-- El CASE evaluaba new.plan_id también cuando el trigger venía de public.plans.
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
  if tg_table_name = 'plans' then
    v_plan_id := new.id;
  else
    v_plan_id := new.plan_id;
  end if;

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
