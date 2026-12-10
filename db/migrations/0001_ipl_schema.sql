-- IPL Insights schema (Supabase / Postgres 17)
-- Lives in its own `ipl` schema, which is NOT exposed through the Supabase Data API.
-- The backend connects as `ipl_app`; its password is set outside this file.

create schema if not exists ipl;

create table if not exists ipl.meta (
  key   text primary key,
  value text not null
);

create table if not exists ipl.matches (
  match_id        integer primary key,
  season          smallint not null,
  match_date      date not null,
  match_number    smallint,
  stage           text not null,
  venue           text not null,
  city            text,
  team1           text not null,
  team2           text not null,
  toss_winner     text,
  toss_decision   text,
  batting_first   text,
  batting_second  text,
  winner          text,
  loser           text,
  result          text not null,
  win_by_runs     smallint,
  win_by_wickets  smallint,
  method          text,
  super_over      boolean not null default false,
  player_of_match text,
  inn1_runs smallint, inn1_wkts smallint, inn1_balls smallint,
  inn2_runs smallint, inn2_wkts smallint, inn2_balls smallint,
  alloc1 smallint, alloc2 smallint,
  pred_team1_prob double precision,
  pred_winner     text,
  pred_correct    boolean,
  run_rate        double precision,
  wkts_per_20     double precision,
  pitch_index     double precision,
  pitch_class     text
);
create index if not exists matches_date_idx   on ipl.matches (match_date);
create index if not exists matches_season_idx on ipl.matches (season);
create index if not exists matches_venue_idx  on ipl.matches (venue);

create table if not exists ipl.innings (
  match_id integer not null,
  innings_no smallint not null,
  season smallint, match_date date, venue text,
  batting_team text, bowling_team text,
  runs smallint, wickets smallint, legal_balls smallint, extras smallint,
  fours smallint, sixes smallint,
  pp_runs smallint, pp_wkts smallint,
  middle_runs smallint, middle_wkts smallint,
  death_runs smallint, death_wkts smallint,
  target_runs smallint, target_balls smallint,
  is_super_over boolean not null default false,
  alloc_balls smallint,
  primary key (match_id, innings_no)
);
create index if not exists innings_date_idx on ipl.innings (match_date);

create table if not exists ipl.deliveries (
  match_id integer not null,
  innings_no smallint not null,
  seq smallint not null,
  season smallint, match_date date, venue text,
  batting_team text, bowling_team text,
  over_no smallint, phase text,
  batter text, non_striker text, bowler text,
  runs_batter smallint, runs_extras smallint, runs_total smallint,
  wides smallint, noballs smallint, byes smallint, legbyes smallint, penalty smallint,
  is_legal boolean, is_four boolean, is_six boolean,
  wicket_kind text, player_out text, fielder text,
  bowler_wicket boolean,
  wkts_before smallint, balls_left smallint,
  exp_runs double precision,
  bat_value double precision,
  wkt_value double precision,
  bowl_value double precision,
  primary key (match_id, innings_no, seq)
);
create index if not exists deliveries_date_idx   on ipl.deliveries (match_date);
create index if not exists deliveries_batter_idx on ipl.deliveries (batter);
create index if not exists deliveries_bowler_idx on ipl.deliveries (bowler);

create table if not exists ipl.match_players (
  match_id integer not null,
  season smallint, match_date date,
  team text not null,
  player text not null,
  is_keeper boolean not null default false,
  primary key (match_id, team, player)
);
create index if not exists match_players_player_idx on ipl.match_players (player);

create table if not exists ipl.batting (
  match_id integer not null,
  innings_no smallint not null,
  season smallint, match_date date, venue text, stage text,
  team text, opponent text,
  player text not null,
  position smallint,
  runs smallint, balls smallint, fours smallint, sixes smallint, dots smallint,
  is_out boolean, dismissal text, dismissed_by text,
  impact double precision,
  primary key (match_id, innings_no, player)
);
create index if not exists batting_player_idx on ipl.batting (player);
create index if not exists batting_date_idx   on ipl.batting (match_date);

create table if not exists ipl.bowling (
  match_id integer not null,
  innings_no smallint not null,
  season smallint, match_date date, venue text, stage text,
  team text, opponent text,
  player text not null,
  balls smallint, runs smallint, wickets smallint, dots smallint,
  fours smallint, sixes smallint, wides smallint, noballs smallint, maidens smallint,
  impact double precision,
  primary key (match_id, innings_no, player)
);
create index if not exists bowling_player_idx on ipl.bowling (player);
create index if not exists bowling_date_idx   on ipl.bowling (match_date);

create table if not exists ipl.fielding (
  match_id integer not null,
  season smallint, match_date date, venue text,
  team text, opponent text,
  player text not null,
  is_keeper boolean not null default false,
  catches smallint, stumpings smallint, run_outs smallint,
  byes_conceded smallint,
  primary key (match_id, player)
);
create index if not exists fielding_player_idx on ipl.fielding (player);
create index if not exists fielding_date_idx   on ipl.fielding (match_date);

create table if not exists ipl.title_odds (
  season smallint not null,
  as_of date not null,
  team text not null,
  p_top4 double precision, p_final double precision, p_title double precision,
  primary key (season, as_of, team)
);

create table if not exists ipl.expected_runs (
  balls_left smallint not null,
  wickets_lost smallint not null,
  exp_runs double precision,
  primary key (balls_left, wickets_lost)
);

create table if not exists ipl.season_baselines (
  season smallint primary key,
  matches smallint,
  avg_first_innings double precision,
  er_scale double precision,
  rr_mean double precision, rr_sd double precision,
  wk_mean double precision, wk_sd double precision,
  champion text, runner_up text
);

-- Backend role: reads everything, reloads data on new Cricsheet releases.
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'ipl_app') then
    create role ipl_app login;
  end if;
end $$;

revoke all on schema ipl from public;
grant usage on schema ipl to ipl_app;
grant select, insert, update, delete, truncate on all tables in schema ipl to ipl_app;
alter default privileges in schema ipl grant select, insert, update, delete, truncate on tables to ipl_app;
alter role ipl_app set search_path = ipl, public;
