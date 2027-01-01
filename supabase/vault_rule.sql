-- 16.0.4: a changed row gets a new updated_at, so the other devices see the change (they ask for what is newer than
-- their last look). Run on both servers, together with the release: older apps replace their own copy with what arrives.

create or replace function public.vault_items_touch() returns trigger
language plpgsql set search_path = '' as $$
begin
    new.updated_at := clock_timestamp();
    return new;
end;
$$;
revoke execute on function public.vault_items_touch() from public, anon, authenticated;

drop trigger if exists vault_items_touch on public.vault_items;
create trigger vault_items_touch before insert or update on public.vault_items
    for each row execute function public.vault_items_touch();
