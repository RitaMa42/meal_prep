-- Prep. community recipes: anyone can browse; signed-in people share their own, and can report others.
-- Run once in Supabase: SQL Editor -> New query -> paste -> Run. Safe to run again.
-- Row-level security: only the author can change or delete a shared recipe. Three reports from
-- different people hide a recipe from everyone but its author until you look at it in the dashboard
-- (Table Editor -> community_recipes: set hidden back to false, or delete the row).

create table if not exists public.community_recipes (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null default auth.uid() references auth.users (id) on delete cascade,
  author      text not null default '' check (char_length(author) <= 40),
  name        text not null check (char_length(name) between 1 and 80),
  recipe      jsonb not null,
  hidden      boolean not null default false,
  reports     integer not null default 0,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  constraint recipe_size check (pg_column_size(recipe) < 20000),
  constraint recipe_is_object check (jsonb_typeof(recipe) = 'object')
);
create index if not exists community_recipes_created_idx on public.community_recipes (created_at desc);

alter table public.community_recipes enable row level security;
drop policy if exists "browse shared recipes" on public.community_recipes;
drop policy if exists "share own recipes"     on public.community_recipes;
drop policy if exists "change own recipes"    on public.community_recipes;
drop policy if exists "unshare own recipes"   on public.community_recipes;

create policy "browse shared recipes" on public.community_recipes for select to anon, authenticated
  using (not hidden or (select auth.uid()) = user_id);
create policy "share own recipes"     on public.community_recipes for insert to authenticated
  with check ((select auth.uid()) = user_id and not hidden and reports = 0);
create policy "change own recipes"    on public.community_recipes for update to authenticated
  using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy "unshare own recipes"   on public.community_recipes for delete to authenticated
  using ((select auth.uid()) = user_id);

-- people may write only these columns; hidden and reports are set by the report trigger below
revoke all on public.community_recipes from anon, authenticated;
grant select on public.community_recipes to anon, authenticated;
grant insert (author, name, recipe) on public.community_recipes to authenticated;
grant update (author, name, recipe, updated_at) on public.community_recipes to authenticated;
grant delete on public.community_recipes to authenticated;

-- reports: one per person per recipe; nobody can read them through the site
create table if not exists public.community_reports (
  recipe_id   uuid not null references public.community_recipes (id) on delete cascade,
  user_id     uuid not null default auth.uid() references auth.users (id) on delete cascade,
  reason      text not null default '' check (char_length(reason) <= 200),
  created_at  timestamptz not null default now(),
  primary key (recipe_id, user_id)
);
alter table public.community_reports enable row level security;
drop policy if exists "report a recipe" on public.community_reports;
create policy "report a recipe" on public.community_reports for insert to authenticated
  with check ((select auth.uid()) = user_id);
revoke all on public.community_reports from anon, authenticated;
grant insert (recipe_id, reason) on public.community_reports to authenticated;

create or replace function public.count_recipe_reports() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  update public.community_recipes r
     set reports = (select count(*) from public.community_reports c where c.recipe_id = new.recipe_id),
         hidden  = r.hidden or (select count(*) from public.community_reports c where c.recipe_id = new.recipe_id) >= 3
   where r.id = new.recipe_id;
  return new;
end $$;
revoke all on function public.count_recipe_reports() from public, anon, authenticated;

drop trigger if exists community_reports_count on public.community_reports;
create trigger community_reports_count after insert on public.community_reports
  for each row execute function public.count_recipe_reports();
