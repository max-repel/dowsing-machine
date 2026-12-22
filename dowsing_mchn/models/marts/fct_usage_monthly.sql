-- One row per Smogon Pokémon per month, format and rating cutoff.
--
-- Grain note: smogon_pokemon is the name Smogon uses (Showdown ID). A few Smogon
-- names map to the same pokemon_id (all 17 Arceus types -> arceus), so pokemon_id
-- is not unique per month/format/cutoff. To get per-pokemon_id usage, sum usage_rate
-- (a team can't have two of the same species, so the forms' shares add up exactly).
with usage as (
    select
        u.* replace (
            -- Smogon's files have no usage column before 2015-08. Every team has 6 Pokémon, so
            -- the weights add up to 6 x teams, and usage = weight / teams.
            coalesce(u.usage_rate, w.pokemon_weight * 6 / sum(w.pokemon_weight) over (partition by u.month, u.format, u.cutoff)) as usage_rate
        ),
        m.pokemon_id
    from {{ ref('stg_smogon__usage') }} u
    left join {{ ref('int_smogon__pokemon_weights') }} w using (month, format, cutoff, pokemon_showdown_id)
    join {{ ref('int_smogon__pokemon_map') }} m on m.smogon_showdown_id = u.pokemon_showdown_id
),

with_history as (
    select
        *,
        rank() over (partition by month, format, cutoff order by usage_rate desc) as usage_rank,
        lag(month)      over w as prev_month,
        lag(usage_rate) over w as prev_usage_rate
    from usage
    window w as (partition by format, cutoff, pokemon_showdown_id order by month)
)

select
    month,
    format,
    cutoff,
    pokemon_showdown_id                             as smogon_pokemon,
    pokemon_id,
    raw_count,
    usage_rate,                                     -- weighted share of teams, 0-1
    usage_rank,                                     -- 1 = most used
    -- Previous month's values; null if the Pokémon wasn't used the month before.
    case when prev_month = month - interval 1 month then prev_usage_rate end as prev_month_usage_rate,
    usage_rate - case when prev_month = month - interval 1 month then prev_usage_rate end as usage_rate_change,
    viability_players,
    viability_gxe_top,
    viability_gxe_99,
    viability_gxe_95
from with_history
