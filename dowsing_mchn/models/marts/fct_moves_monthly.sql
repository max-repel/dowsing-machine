-- Moves on each Pokémon's sets, per month, format and cutoff.
-- usage_share = share of that Pokémon's teams running the move (0-1).
-- Each set has 4 moves, so a Pokémon's shares add up to ~4.
select
    s.month,
    s.format,
    s.cutoff,
    s.pokemon_showdown_id                   as smogon_pokemon,
    pm.pokemon_id,
    mm.move_id,
    s.weight,
    s.weight / w.pokemon_weight             as usage_share
from {{ ref('stg_smogon__moves') }} s
join {{ ref('int_smogon__pokemon_weights') }} w using (month, format, cutoff, pokemon_showdown_id)
join {{ ref('int_smogon__pokemon_map') }} pm on pm.smogon_showdown_id = s.pokemon_showdown_id
join {{ ref('int_smogon__move_map') }} mm on mm.smogon_showdown_id = s.move_showdown_id
