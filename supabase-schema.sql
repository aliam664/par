-- Iran LPR parking — Supabase tables for the auto-update channel + device heartbeat.
-- Run once in the Supabase SQL editor (or via migration) on the chosen project.
-- Only the publishable (anon) key is used by clients; RLS below is the security boundary.
-- service_role key must NEVER be shipped inside the app.

create table if not exists public.lpr_app_releases (
  version text primary key,
  zip_url text not null,
  sha256 text not null,
  notes text,
  force boolean not null default false,
  published boolean not null default true,
  created_at timestamptz not null default now()
);

create table if not exists public.lpr_devices (
  device_id text primary key,
  app_version text,
  hostname text,
  last_seen timestamptz not null default now(),
  status text,
  created_at timestamptz not null default now()
);

alter table public.lpr_app_releases enable row level security;
alter table public.lpr_devices enable row level security;

drop policy if exists "lpr releases public read" on public.lpr_app_releases;
create policy "lpr releases public read"
  on public.lpr_app_releases for select using (published = true);

drop policy if exists "lpr devices anon insert" on public.lpr_devices;
create policy "lpr devices anon insert"
  on public.lpr_devices for insert with check (true);

drop policy if exists "lpr devices anon update" on public.lpr_devices;
create policy "lpr devices anon update"
  on public.lpr_devices for update using (true) with check (true);
