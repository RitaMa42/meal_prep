-- Prep. meal planner: saved profiles (avatar, fridge, preferences) for signed-in users.
-- Run once in Supabase: SQL Editor -> New query -> paste -> Run.
-- Row-level security means each signed-in person can only read and change their own rows.

create table if not exists public.profiles (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null default auth.uid() references auth.users (id) on delete cascade,
  name        text not null default 'Me' check (char_length(name) <= 40),
  avatar      jsonb not null default '{}'::jsonb,   -- face, hair, expression ... choices
  data        jsonb not null default '{}'::jsonb,   -- fridge items, amounts, week settings
  updated_at  timestamptz not null default now(),
  created_at  timestamptz not null default now(),
  constraint data_size check (pg_column_size(data) < 200000)
);

create index if not exists profiles_user_id_idx on public.profiles (user_id);

alter table public.profiles enable row level security;

drop policy if exists "read own profiles"   on public.profiles;
drop policy if exists "add own profiles"    on public.profiles;
drop policy if exists "change own profiles" on public.profiles;
drop policy if exists "delete own profiles" on public.profiles;

create policy "read own profiles"   on public.profiles for select to authenticated
  using ((select auth.uid()) = user_id);
create policy "add own profiles"    on public.profiles for insert to authenticated
  with check ((select auth.uid()) = user_id);
create policy "change own profiles" on public.profiles for update to authenticated
  using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy "delete own profiles" on public.profiles for delete to authenticated
  using ((select auth.uid()) = user_id);

-- signed-out visitors get nothing
revoke all on public.profiles from anon;
grant select, insert, update, delete on public.profiles to authenticated;
