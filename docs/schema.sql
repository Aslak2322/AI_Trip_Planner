-- Run once in the Supabase SQL Editor.

create table searches (
  id bigint generated always as identity primary key,
  created_at timestamptz default now(),
  session_id text,
  user_email text,
  destination text,
  days int,
  pace text,
  interests text[],
  fast_mode boolean,
  compare boolean,
  success boolean,
  total_seconds real,
  model text
);

create table events (
  id bigint generated always as identity primary key,
  created_at timestamptz default now(),
  session_id text,
  user_email text,
  event text,
  props jsonb
);

create table feedback (
  id bigint generated always as identity primary key,
  created_at timestamptz default now(),
  city text,
  poi_id text,
  name text,
  category text,
  vote int,
  widget text
);

create table trips (
  id bigint generated always as identity primary key,
  created_at timestamptz default now(),
  user_email text not null,
  destination text,
  title text,
  answer text,
  state jsonb
);

-- Block Supabase's public API; the app connects as the owner and is not affected.
alter table searches enable row level security;
alter table events   enable row level security;
alter table feedback enable row level security;
alter table trips    enable row level security;
