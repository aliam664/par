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

-- ============================================================================
-- v1.26.3 — مرکز کنترل: سیاست قفل، دستورهای راه دور و جست‌وجوی پلاک بین دستگاه‌ها
-- ============================================================================

create table if not exists public.lpr_device_policy (
  device_id text primary key,
  status text not null default 'active',      -- active | locked | suspended
  note text,
  expires_at timestamptz,                     -- مهلت استفاده (اختیاری)
  updated_at timestamptz not null default now()
);

create table if not exists public.lpr_global_policy (
  id text primary key default 'global',
  status text not null default 'active',      -- active | locked
  note text,
  updated_at timestamptz not null default now()
);

create table if not exists public.lpr_device_commands (
  id bigint generated always as identity primary key,
  device_id text not null,
  command text not null,                      -- UPDATE_NOW
  args jsonb,
  status text not null default 'pending',     -- pending | done | failed
  result text,
  created_at timestamptz not null default now(),
  processed_at timestamptz
);

create table if not exists public.lpr_events (
  id bigint generated always as identity primary key,
  device_id text,
  hostname text,
  app_version text,
  plate_key text not null,
  plate text,
  status int,
  direction text,
  camera text,
  ts timestamptz not null,
  created_at timestamptz not null default now()
);

create index if not exists idx_lpr_events_plate on public.lpr_events (plate_key, ts desc);
create index if not exists idx_lpr_events_ts on public.lpr_events (ts desc);
create index if not exists idx_lpr_device_commands_pending
  on public.lpr_device_commands (device_id, status);

-- ---- RLS -------------------------------------------------------------------
alter table public.lpr_device_policy   enable row level security;
alter table public.lpr_global_policy   enable row level security;
alter table public.lpr_device_commands enable row level security;
alter table public.lpr_events          enable row level security;

-- دستگاه‌ها (کلید anon): سیاست و دستورها را می‌خوانند، رخداد می‌فرستند، دستور را «done» می‌کنند
drop policy if exists "lpr policy devices read" on public.lpr_device_policy;
create policy "lpr policy devices read" on public.lpr_device_policy
  for select using (true);

drop policy if exists "lpr global devices read" on public.lpr_global_policy;
create policy "lpr global devices read" on public.lpr_global_policy
  for select using (true);

drop policy if exists "lpr commands devices read" on public.lpr_device_commands;
create policy "lpr commands devices read" on public.lpr_device_commands
  for select using (true);

drop policy if exists "lpr commands devices done" on public.lpr_device_commands;
create policy "lpr commands devices done" on public.lpr_device_commands
  for update using (true) with check (true);

drop policy if exists "lpr events devices insert" on public.lpr_events;
create policy "lpr events devices insert" on public.lpr_events
  for insert with check (true);

-- مدیر (کاربر واردشده با Supabase Auth): همهٔ اختیارات روی سیاست/دستور/رخداد
drop policy if exists "lpr policy admin all" on public.lpr_device_policy;
create policy "lpr policy admin all" on public.lpr_device_policy
  for all to authenticated using (true) with check (true);

drop policy if exists "lpr global admin all" on public.lpr_global_policy;
create policy "lpr global admin all" on public.lpr_global_policy
  for all to authenticated using (true) with check (true);

drop policy if exists "lpr commands admin all" on public.lpr_device_commands;
create policy "lpr commands admin all" on public.lpr_device_commands
  for all to authenticated using (true) with check (true);

drop policy if exists "lpr events admin read" on public.lpr_events;
create policy "lpr events admin read" on public.lpr_events
  for select to authenticated using (true);

drop policy if exists "lpr devices admin read" on public.lpr_devices;
create policy "lpr devices admin read" on public.lpr_devices
  for select to authenticated using (true);

-- رخدادها فقط برای مدیر خوانده می‌شوند (anon هیچ خوانشی روی رخدادها ندارد).
