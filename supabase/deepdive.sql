-- 17.0: Deep Dive, for Pro accounts. Run after tiers.sql.
--
-- JARVIS 2.5 Lite does two steps of each dive, the plan and the conclusion. The GPU time is free and shared by every
-- user, so these steps have a counter of their own: 2 dives a day (UTC), one plan and one conclusion each. Admins
-- count too. The Edge Function jarvis25 asks here; no app can.

create table if not exists public.deep_dives (
  user_id     uuid not null references auth.users (id) on delete cascade,
  dive_id     uuid not null,
  day         date not null,
  started_at  timestamptz not null default now(),
  report_used boolean not null default false,
  primary key (user_id, dive_id)
);
alter table public.deep_dives enable row level security;
revoke all on public.deep_dives from anon, authenticated;

create or replace function public.deepdive_take(p_user uuid, p_dive uuid, p_step text)
returns table (allowed boolean, remaining integer, reason text)
language plpgsql
security definer
set search_path = ''
as $$
#variable_conflict use_column
declare
  v_limit constant integer := 2;
  v_day constant date := (now() at time zone 'utc')::date;
  v_tier text;
  v_used integer;
begin
  select t.tier into v_tier from public.jarvis_tier(p_user) t;
  if not coalesce(v_tier in ('pro', 'admin'), false) then
    return query select false, 0, 'pro_only'::text;
    return;
  end if;
  perform pg_advisory_xact_lock(hashtext('deepdive' || p_user::text));       -- two at once: one after the other
  delete from public.deep_dives d where d.user_id = p_user and d.day < v_day - 7;
  select count(*) into v_used from public.deep_dives d where d.user_id = p_user and d.day = v_day;

  if p_step = 'plan' then
    if v_used >= v_limit then
      return query select false, 0, 'limit'::text;
      return;
    end if;
    insert into public.deep_dives (user_id, dive_id, day) values (p_user, p_dive, v_day) on conflict do nothing;
    if not found then
      return query select false, v_limit - v_used, 'bad_step'::text;
      return;
    end if;
    return query select true, v_limit - v_used - 1, ''::text;
  elsif p_step = 'report' then
    update public.deep_dives d set report_used = true
     where d.user_id = p_user and d.dive_id = p_dive and not d.report_used and d.started_at > now() - interval '24 hours';
    return query select found, greatest(v_limit - v_used, 0), case when found then '' else 'bad_step' end;
  else
    return query select false, greatest(v_limit - v_used, 0), 'bad_step'::text;
  end if;
end;
$$;

-- The model couldn't answer: the step is given back.
create or replace function public.deepdive_refund(p_user uuid, p_dive uuid, p_step text)
returns void
language sql
security definer
set search_path = ''
as $$
  delete from public.deep_dives where p_step = 'plan' and user_id = p_user and dive_id = p_dive and not report_used;
  update public.deep_dives set report_used = false where p_step = 'report' and user_id = p_user and dive_id = p_dive;
$$;

revoke all on function public.deepdive_take(uuid, uuid, text) from public, anon, authenticated;
revoke all on function public.deepdive_refund(uuid, uuid, text) from public, anon, authenticated;
grant execute on function public.deepdive_take(uuid, uuid, text) to service_role;
grant execute on function public.deepdive_refund(uuid, uuid, text) to service_role;
