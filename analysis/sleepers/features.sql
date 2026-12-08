-- Features for the sleeper backtest, from the dbt marts (read-only).
--
-- Universe: the eight Gen 9 singles tiers. Usage is read at each tier's "reference" cutoff,
-- the second-highest (1695 in OU, 1630 elsewhere: the app's default), and compared with
-- cutoff 0 (every player) and the top cutoff (1825 in OU, 1760 elsewhere).
--
-- One row per tier x month x Pokémon in `grid` (usage 0 where Smogon lists nothing), and one
-- row per candidate in `candidates`: a Pokémon with 0 < usage < 2% in month t. Every feature
-- uses month t and earlier; the label looks 3 months ahead.

create or replace temp table ref as
select format,
       list(distinct cutoff order by cutoff)[-2] as ref_cutoff,
       list(distinct cutoff order by cutoff)[-1] as top_cutoff
from marts.fct_usage_monthly
where format in ('gen9ou', 'gen9ubers', 'gen9uu', 'gen9ru', 'gen9nu', 'gen9pu', 'gen9zu', 'gen9lc')
group by format;

create or replace temp table grid as
with months as (
    select distinct u.format, u.month from marts.fct_usage_monthly u join ref using (format)
),
mons as (
    select distinct u.format, u.smogon_pokemon from marts.fct_usage_monthly u join ref using (format)
)
select
    m.format, m.month, p.smogon_pokemon,
    coalesce(r.usage_rate, 0)   as usage,       -- reference cutoff
    coalesce(a.usage_rate, 0)   as usage_all,   -- cutoff 0
    coalesce(t.usage_rate, 0)   as usage_top,   -- top cutoff
    r.viability_players,                        -- the viability ceiling is the same at every cutoff
    r.viability_gxe_99,
    r.viability_gxe_95,
    row_number() over (partition by m.format, p.smogon_pokemon order by m.month) as month_index
from months m
join mons p using (format)
join ref using (format)
left join marts.fct_usage_monthly r
    on r.format = m.format and r.month = m.month and r.smogon_pokemon = p.smogon_pokemon and r.cutoff = ref.ref_cutoff
left join marts.fct_usage_monthly a
    on a.format = m.format and a.month = m.month and a.smogon_pokemon = p.smogon_pokemon and a.cutoff = 0
left join marts.fct_usage_monthly t
    on t.format = m.format and t.month = m.month and t.smogon_pokemon = p.smogon_pokemon and t.cutoff = ref.top_cutoff;

create or replace temp table candidates as
with g as (
    select
        *,
        median(viability_gxe_99) over (partition by format, month)                 as gxe99_median,
        max(usage) over (partition by format, smogon_pokemon order by month
                         rows between unbounded preceding and current row)        as past_peak,
        lag(usage, 1) over w                                                       as usage_m1,
        lag(usage, 3) over w                                                       as usage_m3,
        lag(usage_top, 3) over w                                                   as usage_top_m3,
        lead(usage, 3) over w                                                      as usage_p3,
        count(*) over (partition by format, smogon_pokemon order by month
                       rows between 1 following and 3 following)                  as n_future
    from grid
    window w as (partition by format, smogon_pokemon order by month)
)
select
    format, month, smogon_pokemon,
    usage, usage_all, usage_top, usage_p3, past_peak,
    -- Label: at or above 4.52% three months later (null when those months aren't out yet).
    case when n_future = 3 then (usage_p3 >= 0.0452)::int end            as breakout,
    -- Comeback: it has been at or above 4.52% in this tier before.
    (past_peak >= 0.0452)::int                                            as returner,
    ln(past_peak + 0.001)                                                 as log_peak,
    ln((usage + 0.001) / (usage_m1 + 0.001))                              as mom_1,
    ln((usage + 0.001) / (usage_m3 + 0.001))                              as mom_3,
    -- Top players vs everyone: > 0 means the top cutoff uses it more than cutoff 0.
    ln((usage_top + 0.001) / (usage_all + 0.001))                         as elite_ratio,
    ln((usage_top + 0.001) / (usage_top_m3 + 0.001))                      as top_mom_3,
    viability_gxe_99 - gxe99_median                                       as gxe99_rel,
    viability_gxe_95                                                      as gxe95,
    ln(1 + viability_players)                                             as log_players
from g
where usage > 0 and usage < 0.02
  and usage_m3 is not null;   -- three months of history
