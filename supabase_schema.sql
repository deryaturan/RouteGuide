-- RouteGuide: run once in Supabase -> SQL Editor.
-- Every row belongs to the signed-in user (Row Level Security).

create table if not exists public.favorites (
  id         uuid primary key default gen_random_uuid(),
  user_id    uuid not null default auth.uid() references auth.users(id) on delete cascade,
  kind       text not null check (kind in ('start', 'place')),
  label      text not null,
  lat        double precision not null,
  lon        double precision not null,
  address    text,
  category   text,
  created_at timestamptz not null default now(),
  unique (user_id, kind, lat, lon)
);

create table if not exists public.saved_routes (
  id         uuid primary key default gen_random_uuid(),
  user_id    uuid not null default auth.uid() references auth.users(id) on delete cascade,
  title      text not null,
  payload    jsonb not null,
  created_at timestamptz not null default now()
);

alter table public.favorites    enable row level security;
alter table public.saved_routes enable row level security;

drop policy if exists "own favorites" on public.favorites;
create policy "own favorites" on public.favorites
  for all to authenticated
  using (auth.uid() = user_id) with check (auth.uid() = user_id);

drop policy if exists "own routes" on public.saved_routes;
create policy "own routes" on public.saved_routes
  for all to authenticated
  using (auth.uid() = user_id) with check (auth.uid() = user_id);
