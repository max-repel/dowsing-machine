-- Presentation table for the app's format overview: one row per Pokémon x month x format x
-- cutoff, with display name, types and sprite joined in, so the app can just filter:
--   where format = 'gen9ou' and cutoff = 1695 and month = '2026-11-01' and usage_rank <= 20
--
-- Built only from marts. usage_rate, its month-over-month change and the viability numbers
-- are defined in fct_usage_monthly; this model only reshapes them for reading.
with usage as (
    select
        u.month,
        u.format,
        u.cutoff,
        u.smogon_pokemon,
        u.pokemon_id,
        u.usage_rate,                           -- share of all teams in the format, 0-1
        u.prev_month_usage_rate,                -- null if not used the month before
        u.usage_rate_change,
        u.viability_players,
        u.viability_gxe_top,
        -- row_number, not rank: ties get distinct ranks (broken by Showdown ID), so
        -- "usage_rank <= 20" returns exactly 20.
        row_number() over (
            partition by u.month, u.format, u.cutoff
            order by u.usage_rate desc, u.smogon_pokemon
        )                                       as usage_rank
    from {{ ref('fct_usage_monthly') }} u
)

select
    u.month,
    u.format,
    u.cutoff,
    u.smogon_pokemon,
    u.pokemon_id,
    p.display_name,
    g.type_1,                               -- as of the format's generation
    g.type_2,
    g.sprite_url,
    u.usage_rate,
    u.usage_rank,
    u.prev_month_usage_rate,
    u.usage_rate_change,
    -- Last month's rank, when the Pokémon was used last month (same rule as prev_month_usage_rate).
    case
        when lag(u.month) over w = u.month - interval 1 month then lag(u.usage_rank) over w
    end                                     as prev_month_usage_rank,
    u.viability_players,
    u.viability_gxe_top,
    f.num_battles                           -- battles in the format that month (same for every cutoff)
from usage u
join {{ ref('rpt_pokemon') }} p using (smogon_pokemon)
join {{ ref('dim_format') }} d using (format)
join {{ ref('rpt_pokemon_generations') }} g using (smogon_pokemon, generation_id)
join {{ ref('fct_format_monthly') }} f using (month, format, cutoff)
window w as (partition by u.format, u.cutoff, u.smogon_pokemon order by u.month)
-- Sorted by the overview's filter columns (format, cutoff, month) so zone maps skip
-- everything else; see rpt_pokemon_abilities_monthly.
order by u.format, u.cutoff, u.month, u.usage_rank
