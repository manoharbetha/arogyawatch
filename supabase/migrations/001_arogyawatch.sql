-- Run once as the project database administrator, before seed.sql.
-- This script creates a new role without a password. Set it separately.
begin;
create role arogya_app login noinherit;
create schema arogya;
revoke all on schema arogya from public;
grant usage on schema arogya to arogya_app;
set local search_path = arogya, pg_catalog;

create table districts (
    district text primary key,
    latitude double precision not null check (latitude between -90 and 90),
    longitude double precision not null check (longitude between -180 and 180)
);

create table weather_daily (
    row_id integer not null check (row_id > 0),
    state text not null check (state = 'Andhra Pradesh'),
    district text references districts not null,
    source text not null check (source = 'simulated'),
    date date not null,
    temperature_c double precision not null check (temperature_c between -50 and 60),
    humidity_pct integer not null check (humidity_pct between 0 and 100),
    rain_mm double precision not null check (rain_mm between 0 and 2000),
    extreme_heat boolean not null,
    extreme_cold boolean not null,
    hot_threshold_c integer not null check (hot_threshold_c <= 60),
    cold_threshold_c integer not null check (cold_threshold_c >= -50),
    primary key (district, date),
    unique (district, row_id),
    check (hot_threshold_c > cold_threshold_c),
    check (extreme_heat = (temperature_c >= hot_threshold_c)),
    check (extreme_cold = (temperature_c <= cold_threshold_c))
);

create table cases_weekly (
    district text references districts not null,
    week_end date not null,
    dengue integer check (dengue between 0 and 1000000),
    malaria integer check (malaria between 0 and 1000000),
    chikungunya integer check (chikungunya between 0 and 1000000),
    waterborne integer check (waterborne between 0 and 1000000),
    heat_illness integer check (heat_illness between 0 and 1000000),
    source text not null check (source = 'simulated'),
    primary key (district, week_end)
);

create table hospital_snapshots (
    district text references districts not null,
    as_of date not null,
    facility text not null check (length(trim(facility)) > 0),
    total_beds integer not null check (total_beds between 1 and 1000000),
    occupied_beds integer not null check (occupied_beds between 0 and total_beds),
    medicine_units integer not null check (medicine_units between 0 and 1000000),
    diagnostic_kits integer not null check (diagnostic_kits between 0 and 1000000),
    staff_available integer not null check (staff_available between 0 and 1000000),
    source text not null check (source = 'simulated'),
    primary key (district, as_of, facility)
);

create table forecast_samples (
    district text primary key references districts,
    temperature_c double precision not null check (temperature_c between -50 and 60),
    humidity_pct integer not null check (humidity_pct between 0 and 100),
    rain_mm double precision not null check (rain_mm between 0 and 2000),
    daily_rain_mm double precision[] not null,
    check (array_ndims(daily_rain_mm) = 1 and cardinality(daily_rain_mm) = 7
           and array_position(daily_rain_mm, null) is null
           and 0 <= all(daily_rain_mm) and 2000 >= all(daily_rain_mm))
);

-- Admin-managed allowlist. UUIDs must correspond to Supabase Auth users.
create table members (
    user_id uuid primary key,
    display_name text not null check (length(trim(display_name)) between 1 and 80),
    role text not null check (role in ('analyst', 'reviewer')),
    active boolean not null default true
);

create table reports (
    id text primary key check (id ~ '^[a-f0-9]{24}$'),
    district text not null references districts,
    mode text not null check (mode in ('dataset','heatwave','heavy_rainfall',
                                        'disease_surge','hospital_shortage','custom')),
    saved_at timestamptz not null,
    last_run timestamptz not null,
    summary text not null,
    payload jsonb not null check (jsonb_typeof(payload) = 'object')
);
create index reports_by_district on reports (district, mode, last_run desc);
create index reports_by_time on reports (last_run desc);

create table alerts (
    report_id text not null references reports,
    alert_id text not null,
    payload jsonb not null check (jsonb_typeof(payload) = 'object'),
    status text not null default 'pending' check (status in ('pending','approved','dismissed')),
    reviewer text,
    reviewed_by uuid references members,
    note text check (length(note) <= 500),
    reviewed_at timestamptz,
    primary key (report_id, alert_id),
    check ((status = 'pending' and reviewer is null and reviewed_by is null and reviewed_at is null and note is null)
        or (status <> 'pending' and reviewer is not null and reviewed_by is not null and reviewed_at is not null))
);
create index alerts_by_status on alerts (status, report_id);

-- Even a direct database client using the app role cannot edit source rows,
-- manage members, delete reports or reverse a final review.
revoke all on all tables in schema arogya from public;
grant select on all tables in schema arogya to arogya_app;
grant insert, update (last_run) on reports to arogya_app;
grant insert (report_id, alert_id, payload),
      update (status, reviewer, reviewed_by, note, reviewed_at) on alerts to arogya_app;

do $$
declare t text;
begin
    foreach t in array array['districts','weather_daily','cases_weekly','hospital_snapshots',
                             'forecast_samples','members','reports','alerts']
    loop
        execute format('alter table arogya.%I enable row level security', t);
        execute format('create policy app_read on arogya.%I for select to arogya_app using (true)', t);
    end loop;
end $$;

create policy save_report on reports for insert to arogya_app with check (true);
create policy rerun_report on reports for update to arogya_app using (true) with check (true);
create policy queue_alert on alerts for insert to arogya_app with check (status = 'pending');
create policy review_pending on alerts for update to arogya_app using (status = 'pending')
    with check (status in ('approved','dismissed') and exists (
        select 1 from arogya.members m where m.user_id = reviewed_by and m.active
            and m.role = 'reviewer' and m.display_name = reviewer
    ));
commit;
