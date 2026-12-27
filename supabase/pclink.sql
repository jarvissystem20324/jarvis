-- Phone to PC (15.4.21q2): jobs from the Android app to the user's own PC. Run after schema.sql.
--
-- Every row is encrypted on the phone or the PC with the account's data key, like vault_items: the
-- server passes messages on and can't read them. Rows live for one day at most.

create table if not exists public.pc_link (
    user_id uuid not null references auth.users (id) on delete cascade,
    job_id text not null check (job_id ~ '^[A-Za-z0-9_-]{1,64}$'),
    part text not null check (part ~ '^(here|job|stop|answer|state|file-[0-9]{1,2}-[0-9]{1,2})$'),
    ciphertext text not null check (char_length(ciphertext) < 2000000),
    nonce text not null check (char_length(nonce) <= 64),
    updated_at timestamptz not null default now(),
    primary key (user_id, job_id, part)
);

alter table public.pc_link enable row level security;
revoke all on public.pc_link from anon, authenticated;
grant select, insert, update, delete on public.pc_link to authenticated;

drop policy if exists "own pc link" on public.pc_link;
create policy "own pc link" on public.pc_link
    for all to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);

-- The server's clock decides how old a row is, so a phone with a wrong clock still works.
create or replace function public.age_seconds(public.pc_link) returns integer
language sql stable set search_path = '' as $$
    select greatest(0, extract(epoch from now() - $1.updated_at))::integer
$$;
revoke execute on function public.age_seconds(public.pc_link) from public, anon;
grant execute on function public.age_seconds(public.pc_link) to authenticated;

-- Yesterday's rows go, and one account can't fill the database: 200 rows, 40 MB.
create or replace function public.pc_link_tidy() returns trigger
language plpgsql set search_path = '' as $$
declare
    v_rows integer;
    v_size bigint;
begin
    new.updated_at := now();
    if tg_op = 'INSERT' then
        delete from public.pc_link
         where user_id = new.user_id and updated_at < now() - interval '1 day'
           and (job_id, part) <> (new.job_id, new.part);
        if new.part <> 'here' then
            select count(*), coalesce(sum(octet_length(ciphertext)), 0) into v_rows, v_size
              from public.pc_link where user_id = new.user_id;
            if v_rows >= 200 or v_size > 40000000 then
                raise exception 'Too much waiting between your phone and PC. Try again tomorrow, or clear the list.';
            end if;
        end if;
    end if;
    return new;
end;
$$;
revoke execute on function public.pc_link_tidy() from public, anon, authenticated;

drop trigger if exists pc_link_tidy on public.pc_link;
create trigger pc_link_tidy before insert or update on public.pc_link
    for each row execute function public.pc_link_tidy();
