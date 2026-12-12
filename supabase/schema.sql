-- JARVIS accounts and sync: run this once in your Supabase project
-- (Dashboard → SQL Editor → New query → paste → Run).
--
-- The server only ever stores ciphertext. Every chat and every API key is
-- encrypted on the user's own device with a key the server never sees, so a
-- leak of this database leaks nothing readable. Row-level security makes
-- sure each signed-in user can reach only their own rows.

-- One row per user: their data key, locked twice (by password, by recovery code).
create table if not exists public.profiles (
    user_id uuid primary key references auth.users (id) on delete cascade,
    kdf text not null default 'argon2id-v1',
    wrapped_key_password text not null,     -- the data key, encrypted with the password-derived key
    wrapped_key_recovery text not null,     -- the same data key, encrypted with the recovery-code key
    recovery_salt text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

-- One row per synced thing: a chat, the API keys, settings.
create table if not exists public.vault_items (
    user_id uuid not null references auth.users (id) on delete cascade,
    kind text not null check (kind in ('chat', 'keys', 'settings')),
    item_id text not null check (char_length(item_id) between 1 and 200),
    ciphertext text not null check (char_length(ciphertext) < 2000000),   -- base64, about 1.5 MB at most
    nonce text not null,
    deleted boolean not null default false,
    updated_at timestamptz not null default now(),
    primary key (user_id, kind, item_id)
);

create index if not exists vault_items_user_updated on public.vault_items (user_id, updated_at);

alter table public.profiles enable row level security;
alter table public.vault_items enable row level security;

drop policy if exists "own profile" on public.profiles;
create policy "own profile" on public.profiles
    for all using (auth.uid() = user_id) with check (auth.uid() = user_id);

drop policy if exists "own items" on public.vault_items;
create policy "own items" on public.vault_items
    for all using (auth.uid() = user_id) with check (auth.uid() = user_id);

-- Deleting an account removes everything (auth.users cascades to both tables).

-- ============================================================================
-- 15.0: usage sharing (consent only) and admin accounts.
-- Usage is recorded only for accounts that ticked "share my usage" (off by
-- default): minutes per day, continent (from the device's time zone), platform
-- and app version. Never chats, files, IP addresses or exact locations.
-- ============================================================================

alter table public.profiles add column if not exists share_usage boolean not null default false;

-- Admins are managed only by the project owner (no row policies = no app access).
create table if not exists public.admins (
    user_id uuid primary key references auth.users (id) on delete cascade,
    added_at timestamptz not null default now()
);
alter table public.admins enable row level security;

create table if not exists public.usage_daily (
    user_id uuid not null references auth.users (id) on delete cascade,
    day date not null default current_date,
    platform text not null check (platform in ('windows', 'android', 'web')),
    continent text not null check (continent in ('Europe', 'Asia', 'Africa', 'North America', 'South America',
                                                  'Oceania', 'Antarctica', 'Unknown')),
    minutes integer not null default 0 check (minutes between 0 and 1440),
    version text not null default '',
    primary key (user_id, day, platform)
);
alter table public.usage_daily enable row level security;
drop policy if exists "read own usage" on public.usage_daily;
create policy "read own usage" on public.usage_daily for select using (auth.uid() = user_id);

-- is_admin(), log_usage() and admin_usage() are defined in the Supabase project
-- (migration "usage_sharing_and_admins"): log_usage adds at most 10 minutes per
-- call to the caller's own row and only if share_usage is on; admin_usage
-- refuses anyone not in public.admins.
-- To add an admin:  insert into public.admins (user_id) select id from auth.users where email = '…';
