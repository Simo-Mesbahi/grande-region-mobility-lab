begin;

create schema if not exists mobility_lab;
revoke all on schema mobility_lab from public, anon, authenticated;
grant usage on schema mobility_lab to service_role;

create table mobility_lab.model_runs (
  model_sha256 text primary key check (model_sha256 ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default now(),
  family text not null check (length(family) between 1 and 100),
  train_from date not null,
  trained_through date not null,
  test_from date not null,
  test_through date not null,
  report jsonb not null check (jsonb_typeof(report) = 'object'),
  check (train_from <= trained_through and trained_through < test_from and test_from <= test_through)
);

create table mobility_lab.source_snapshots (
  source text not null check (length(source) between 1 and 100),
  service_date date not null,
  sha256 text not null check (sha256 ~ '^[0-9a-f]{64}$'),
  recorded_at timestamptz not null default now(),
  records integer check (records >= 0),
  source_url text not null check (source_url like 'https://%'),
  primary key (source, service_date, sha256)
);

alter table mobility_lab.model_runs enable row level security;
alter table mobility_lab.source_snapshots enable row level security;
revoke all on all tables in schema mobility_lab from public, anon, authenticated;
grant select,insert on all tables in schema mobility_lab to service_role;

commit;
