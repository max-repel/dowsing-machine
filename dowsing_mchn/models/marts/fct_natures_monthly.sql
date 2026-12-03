-- Natures, per Pokémon, month, format and cutoff: spreads summed by nature.
-- (This is what the old loader produced; the full EV spreads are in stg_smogon__spreads.)
-- usage_share = share of that Pokémon's teams using the nature (adds up to 1).
with by_nature as (
    select
        month,
        format,
        cutoff,
        pokemon_showdown_id,
        nature_name,
        sum(weight) as weight
    from {{ ref('stg_smogon__spreads') }}
    group by all
)

select
    s.month,
    s.format,
    s.cutoff,
    s.pokemon_showdown_id                   as smogon_pokemon,
    pm.pokemon_id,
    n.nature_id,
    s.nature_name,
    s.weight,
    s.weight / w.pokemon_weight             as usage_share
from by_nature s
join {{ ref('int_smogon__pokemon_weights') }} w using (month, format, cutoff, pokemon_showdown_id)
join {{ ref('int_smogon__pokemon_map') }} pm on pm.smogon_showdown_id = s.pokemon_showdown_id
left join {{ ref('stg_pokeapi__natures') }} n on n.nature_name = s.nature_name
