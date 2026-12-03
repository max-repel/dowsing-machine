-- Each Pokémon's total weighted team count per month, format and cutoff.
-- Every Pokémon has exactly one ability, so its ability weights add up to this total.
-- It's the denominator for every "share of this Pokémon's teams" column in the marts
-- (items, tera types and natures also add up to 1x; moves to 4x; teammates to ~5x).
select
    month,
    format,
    cutoff,
    pokemon_showdown_id,
    sum(weight) as pokemon_weight
from {{ ref('stg_smogon__abilities') }}
group by all
