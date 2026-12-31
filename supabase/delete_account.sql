-- Delete my account (31 December 2026). Run on BOTH servers, after the other files.
--
-- Deletes the caller's own account and nothing else: every JARVIS table points at auth.users with
-- "on delete cascade", so the synced chats and keys, usage, limits, phone jobs, Pro gift and sign-ins
-- go with it. The app calls it on each server in turn (jarvis/account.py, delete_account).
--
-- The caller must have signed in with the password (or an emailed code) in the last 10 minutes. The time
-- is in the sign-in token itself and renewing a session doesn't change it, so an old session left open
-- on some device can't delete the account.
-- Admin accounts are refused: losing the last one would lock the admin dashboard.

create or replace function public.delete_my_account()
returns void
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_user uuid := (select auth.uid());
  v_signed_in bigint;
begin
  if v_user is null then
    raise exception 'Sign in to delete your account.';
  end if;
  select max((m.value ->> 'timestamp')::bigint) into v_signed_in
    from jsonb_array_elements(
           case when jsonb_typeof((select auth.jwt()) -> 'amr') = 'array'
                then (select auth.jwt()) -> 'amr' else '[]'::jsonb end) as m(value)
   where m.value ->> 'method' in ('password', 'otp');
  if v_signed_in is null or v_signed_in < extract(epoch from now()) - 600 then
    raise exception 'Enter your password again to delete your account.';
  end if;
  if exists (select 1 from public.admins a where a.user_id = v_user) then
    raise exception 'This is an admin account, so it can''t be deleted from the app.';
  end if;
  delete from auth.users u where u.id = v_user;
end;
$$;

revoke all on function public.delete_my_account() from public, anon;
grant execute on function public.delete_my_account() to authenticated;
