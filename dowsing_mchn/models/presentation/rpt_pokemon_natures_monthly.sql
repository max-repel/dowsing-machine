-- Presentation table for the app: one row per Pokémon x nature x month x format x cutoff,
-- with names joined in and ranks precomputed, so the app can just filter:
--   where smogon_pokemon = 'dragonite' and format = 'gen9ou' and cutoff = 1695 and nature_rank <= 3
--
-- Built only from marts (facts + dims). Definitions such as usage_share live in
-- fct_natures_monthly; this model only reshapes them for reading.
select
    f.month,
    f.format,
    f.cutoff,
    f.smogon_pokemon,                       -- Showdown ID; keeps Arceus forms apart
    f.pokemon_id,
    p.pokemon_name,
    u.usage_rate                            as pokemon_usage_rate,
    u.usage_rank                            as pokemon_usage_rank,
    f.nature_id,
    n.nature_name,
    n.increased_stat,                       -- null for neutral natures
    n.decreased_stat,
    f.usage_share,                          -- share of this Pokémon's teams using the nature
    -- row_number, not rank: ties get distinct ranks (broken by name).
    row_number() over (
        partition by f.month, f.format, f.cutoff, f.smogon_pokemon
        order by f.usage_share desc, n.nature_name
    )                                       as nature_rank
from {{ ref('fct_natures_monthly') }} f
join {{ ref('dim_nature') }} n using (nature_id)
join {{ ref('dim_pokemon') }} p using (pokemon_id)
left join {{ ref('fct_usage_monthly') }} u
    on  u.month = f.month
    and u.format = f.format
    and u.cutoff = f.cutoff
    and u.smogon_pokemon = f.smogon_pokemon
