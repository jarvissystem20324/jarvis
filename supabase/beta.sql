-- JARVIS 2.5 Lite free beta (13 December 2026): signed-in, verified accounts get 2 requests per 2 hours.
-- The 2 hours start with the first request; after that the count starts again (like ChatGPT's limits).
-- Only the jarvis25 Edge Function (service role) can count or refund; users can read their own row.
-- Admins (public.admins) are not counted.

create table if not exists public.beta_requests (
  user_id      uuid primary key references auth.users (id) on delete cascade,
  window_start timestamptz not null default now(),
  used         integer not null default 0 check (used >= 0 and used <= 100000)
);
alter table public.beta_requests enable row level security;

drop policy if exists "read own beta use" on public.beta_requests;
create policy "read own beta use" on public.beta_requests
  for select to authenticated using ((select auth.uid()) = user_id);

-- Takes one request if the user has any left in their current 2-hour window.
-- remaining = requests left after this one, or -1 when there are none; resets_at = when the window ends.
create or replace function public.beta_take(p_user uuid, p_limit integer, p_window interval default interval '2 hours')
returns table (remaining integer, resets_at timestamptz)
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_row public.beta_requests%rowtype;
begin
  insert into public.beta_requests (user_id, window_start, used)
  values (p_user, now(), 0)
  on conflict (user_id) do nothing;

  select * into v_row from public.beta_requests where user_id = p_user for update;

  if v_row.window_start + p_window <= now() then
    v_row.window_start := now();
    v_row.used := 0;
  end if;

  if v_row.used >= p_limit then
    return query select -1, v_row.window_start + p_window;
    return;
  end if;

  update public.beta_requests
     set window_start = v_row.window_start, used = v_row.used + 1
   where user_id = p_user;
  return query select p_limit - (v_row.used + 1), v_row.window_start + p_window;
end;
$$;

-- Gives a request back when the model couldn't answer, so failures don't cost the user.
create or replace function public.beta_refund(p_user uuid)
returns void
language sql
security definer
set search_path = ''
as $$
  update public.beta_requests set used = greatest(used - 1, 0) where user_id = p_user;
$$;

revoke all on function public.beta_take(uuid, integer, interval) from public, anon, authenticated;
revoke all on function public.beta_refund(uuid) from public, anon, authenticated;
grant execute on function public.beta_take(uuid, integer, interval) to service_role;
grant execute on function public.beta_refund(uuid) to service_role;
