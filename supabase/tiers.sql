-- Free and Pro accounts (25 December 2026). Run after schema.sql and beta.sql.
--
-- Free: every JARVIS account. Pro: gifted by an admin, never sold.
-- Every limit is decided here, in jarvis_tier(); the Edge Functions (jarvis25, coder) only apply it
-- and the app only shows it. To change a limit, change jarvis_tier().

create table if not exists public.pro_gifts (
  user_id    uuid primary key references auth.users (id) on delete cascade,
  gifted_at  timestamptz not null default now(),       -- the last change: given, extended or taken back
  gifted_by  uuid references auth.users (id) on delete set null,
  expires_at timestamptz                              -- null: no end date
);
alter table public.pro_gifts enable row level security;
revoke all on public.pro_gifts from anon, authenticated;
grant select on public.pro_gifts to authenticated;
drop policy if exists "read own gift" on public.pro_gifts;
create policy "read own gift" on public.pro_gifts
  for select to authenticated using ((select auth.uid()) = user_id);

-- Coding tokens written per account per day (UTC).
create table if not exists public.coder_usage (
  user_id uuid not null references auth.users (id) on delete cascade,
  day     date not null,
  tokens  integer not null default 0 check (tokens >= 0),
  primary key (user_id, day)
);
alter table public.coder_usage enable row level security;
revoke all on public.coder_usage from anon, authenticated;
grant select on public.coder_usage to authenticated;
drop policy if exists "read own coding use" on public.coder_usage;
create policy "read own coding use" on public.coder_usage
  for select to authenticated using ((select auth.uid()) = user_id);

-- What an account gets right now. p_now is only there so the dates can be tested.
-- Free is doubled until the end of 15 January 2027 in Istanbul (UTC+3).
create or replace function public.jarvis_tier(p_user uuid, p_now timestamptz default now())
returns table (tier text, chat_limit integer, coder_limit integer, pro_until timestamptz, boost_until timestamptz)
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_boost constant timestamptz := '2027-01-16 00:00:00+03';
  v_gift public.pro_gifts%rowtype;
begin
  if exists (select 1 from public.admins a where a.user_id = p_user) then
    return query select 'admin'::text, 10, 40000, null::timestamptz, null::timestamptz;
    return;
  end if;
  select * into v_gift from public.pro_gifts g
   where g.user_id = p_user and (g.expires_at is null or g.expires_at > p_now);
  if found then
    return query select 'pro'::text, 10, 40000, v_gift.expires_at, null::timestamptz;
  elsif p_now < v_boost then
    return query select 'free'::text, 4, 20000, null::timestamptz, v_boost;
  else
    return query select 'free'::text, 2, 10000, null::timestamptz, null::timestamptz;
  end if;
end;
$$;

-- Sets tokens aside before the model is asked, so two agents at once can't pass the limit.
-- granted = 0 when too little is left for a useful answer.
create or replace function public.coder_take(p_user uuid, p_limit integer, p_want integer)
returns table (granted integer, day date, remaining integer)
language plpgsql
security definer
set search_path = ''
as $$
#variable_conflict use_column
declare
  v_day date := (now() at time zone 'utc')::date;
  v_used integer;
  v_grant integer;
begin
  insert into public.coder_usage (user_id, day, tokens) values (p_user, v_day, 0)
  on conflict (user_id, day) do nothing;
  select c.tokens into v_used from public.coder_usage c
   where c.user_id = p_user and c.day = v_day for update;
  v_grant := least(greatest(p_want, 0), p_limit - v_used);
  if v_grant < 500 then
    return query select 0, v_day, greatest(p_limit - v_used, 0);
    return;
  end if;
  update public.coder_usage c set tokens = v_used + v_grant
   where c.user_id = p_user and c.day = v_day;
  return query select v_grant, v_day, p_limit - v_used - v_grant;
end;
$$;

-- After the answer: what was set aside becomes what was really written (0 when it failed).
create or replace function public.coder_settle(p_user uuid, p_day date, p_granted integer, p_used integer)
returns integer
language sql
security definer
set search_path = ''
as $$
  update public.coder_usage
     set tokens = greatest(tokens - p_granted + least(greatest(p_used, 0), p_granted), 0)
   where user_id = p_user and day = p_day
  returning tokens;
$$;

-- --- the admin dashboard -------------------------------------------------------------------

create or replace function public.gift_pro(p_email text, p_days integer default null)
returns timestamptz
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_user uuid;
  v_until timestamptz;
begin
  if not exists (select 1 from public.admins a where a.user_id = (select auth.uid())) then
    raise exception 'Only JARVIS admins can gift Pro.';
  end if;
  if p_days is not null and (p_days < 1 or p_days > 3650) then
    raise exception 'Pro can last from 1 day to 10 years, or have no end date.';
  end if;
  select u.id into v_user from auth.users u where lower(u.email) = lower(trim(p_email));
  if v_user is null then
    raise exception 'No JARVIS account uses that email. They need to sign up first.';
  end if;
  v_until := now() + make_interval(days => p_days);       -- null when there is no end date
  insert into public.pro_gifts (user_id, gifted_at, gifted_by, expires_at)
  values (v_user, now(), (select auth.uid()), v_until)
  on conflict (user_id) do update
    set gifted_at = excluded.gifted_at, gifted_by = excluded.gifted_by, expires_at = excluded.expires_at;
  return v_until;
end;
$$;

create or replace function public.end_pro(p_email text)
returns boolean
language plpgsql
security definer
set search_path = ''
as $$
begin
  if not exists (select 1 from public.admins a where a.user_id = (select auth.uid())) then
    raise exception 'Only JARVIS admins can end Pro.';
  end if;
  -- Ended, not deleted: the other JARVIS server may still hold the old gift, and the mirror keeps
  -- whichever change is newer. A deleted row would let the old gift come back.
  update public.pro_gifts g set gifted_at = now(), gifted_by = (select auth.uid()), expires_at = now()
    from auth.users u
   where g.user_id = u.id and lower(u.email) = lower(trim(p_email))
     and (g.expires_at is null or g.expires_at > now());
  return found;
end;
$$;

create or replace function public.pro_list()
returns table (email text, gifted_at timestamptz, expires_at timestamptz, active boolean)
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
  if not exists (select 1 from public.admins a where a.user_id = (select auth.uid())) then
    raise exception 'Only JARVIS admins can see this.';
  end if;
  return query
    select u.email::text, g.gifted_at, g.expires_at, (g.expires_at is null or g.expires_at > now())
      from public.pro_gifts g join auth.users u on u.id = g.user_id
     order by g.gifted_at desc;
end;
$$;

revoke all on function public.jarvis_tier(uuid, timestamptz) from public, anon, authenticated;
revoke all on function public.coder_take(uuid, integer, integer) from public, anon, authenticated;
revoke all on function public.coder_settle(uuid, date, integer, integer) from public, anon, authenticated;
grant select, insert, update on public.pro_gifts to service_role;      -- the mirror copies gifts
grant select on public.coder_usage to service_role;
grant execute on function public.jarvis_tier(uuid, timestamptz) to service_role;
grant execute on function public.coder_take(uuid, integer, integer) to service_role;
grant execute on function public.coder_settle(uuid, date, integer, integer) to service_role;

revoke all on function public.gift_pro(text, integer) from public, anon;
revoke all on function public.end_pro(text) from public, anon;
revoke all on function public.pro_list() from public, anon;
grant execute on function public.gift_pro(text, integer) to authenticated;
grant execute on function public.end_pro(text) to authenticated;
grant execute on function public.pro_list() to authenticated;
