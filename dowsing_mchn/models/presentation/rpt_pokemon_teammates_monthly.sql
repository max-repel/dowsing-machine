-- Presentation table for the app: one row per Pokémon x teammate x month x format x cutoff,
-- with names joined in and ranks precomputed, so the app can just filter:
--   where smogon_pokemon = 'dragonite' and format = 'gen9ou' and cutoff = 1695 and teammate_rank <= 3
--
-- Built only from marts. Unlike the other rpt tables this one is a subset of its fact:
-- fct_teammates_monthly has ~31M rows, most of them partners that are never near the top.
-- Kept: every month of every (Pokémon, teammate) pair that ranked in the Pokémon's top
-- var('rpt_top_partners') in at least one month. The app only charts things that were in
-- the top N (N <= 8) at some point, so it loses nothing, and lines keep their full history
-- instead of dropping to 0 when a teammate slips to a lower rank.
with ranked as (
    select
        f.*,
        -- row_number, not rank: ties get distinct ranks (broken by Showdown ID), so
        -- "teammate_rank <= 3" always returns exactly 3 teammates.
        row_number() over (
            partition by f.month, f.format, f.cutoff, f.smogon_pokemon
            order by f.usage_share desc, f.smogon_teammate
        ) as teammate_rank
    from {{ ref('fct_teammates_monthly') }} f
),

kept as (
    select *
    from ranked
    qualify min(teammate_rank) over (
        partition by format, cutoff, smogon_pokemon, smogon_teammate
    ) <= {{ var('rpt_top_partners') }}
)

select
    k.month,
    k.format,
    k.cutoff,
    k.smogon_pokemon,                       -- Showdown ID; keeps Arceus forms apart
    k.pokemon_id,
    p.pokemon_name,
    u.usage_rate                            as pokemon_usage_rate,
    u.usage_rank                            as pokemon_usage_rank,
    k.smogon_teammate,
    k.teammate_pokemon_id,
    {{ smogon_form_name('t.pokemon_name', 'k.smogon_teammate') }} as teammate_name,
    t.sprite_url                            as teammate_sprite_url,
    k.usage_share,                          -- share of this Pokémon's teams that include the teammate
    k.teammate_rank
from kept k
join {{ ref('dim_pokemon') }} p on p.pokemon_id = k.pokemon_id
join {{ ref('dim_format') }} d on d.format = k.format
join {{ ref('dim_pokemon_generation') }} t on t.pokemon_id = k.teammate_pokemon_id and t.generation_id = d.generation_id
left join {{ ref('fct_usage_monthly') }} u
    on  u.month = k.month
    and u.format = k.format
    and u.cutoff = k.cutoff
    and u.smogon_pokemon = k.smogon_pokemon
-- Stored sorted by the app's filter columns: DuckDB keeps min/max per block of rows
-- (zone maps), so a query for one Pokémon reads only the few blocks that hold it
-- instead of the whole table. Grouping similar rows also compresses better.
order by k.format, k.cutoff, k.smogon_pokemon, k.month, teammate_rank
