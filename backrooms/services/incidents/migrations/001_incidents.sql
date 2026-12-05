-- Nexova centralized incident manager schema.
-- Applied idempotently by the Inventory API startup hook and by the seed script.

create table if not exists incidents (
  id uuid primary key default gen_random_uuid(),
  title text not null,
  description text not null,
  category text not null check (
    category in (
      'technical_failure',
      'process_error',
      'client_complaint',
      'candidate_issue',
      'staff_issue',
      'sla_breach',
      'data_quality',
      'other'
    )
  ),
  status text not null default 'open' check (
    status in ('open', 'in_progress', 'resolved', 'discarded')
  ),
  origin text not null check (origin in ('customer', 'branch', 'internal')),
  branch text not null check (
    branch in ('central', 'valencia_operations', 'miami_office', 'remote')
  ),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists ix_incidents_status on incidents (status);
create index if not exists ix_incidents_category on incidents (category);
create index if not exists ix_incidents_origin on incidents (origin);
create index if not exists ix_incidents_branch on incidents (branch);
create index if not exists ix_incidents_created_at on incidents (created_at);

-- Internal idempotency map for the CSV seed script. The CSV ticket_id is not
-- part of the user-facing Incident model, per the CIM briefing.
create table if not exists incident_seed_refs (
  ticket_id text primary key,
  incident_id uuid not null references incidents(id) on delete cascade,
  created_at timestamptz not null default now()
);

create index if not exists ix_incident_seed_refs_incident
  on incident_seed_refs (incident_id);

alter table incidents enable row level security;
alter table incident_seed_refs enable row level security;

do $$
begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    revoke all on table incidents from anon;
    revoke all on table incident_seed_refs from anon;
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    revoke all on table incidents from authenticated;
    revoke all on table incident_seed_refs from authenticated;
  end if;
end $$;
