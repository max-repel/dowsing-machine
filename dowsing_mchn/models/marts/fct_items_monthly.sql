-- Held items, per Pokémon, month, format and cutoff.
-- usage_share = share of that Pokémon's teams holding the item (0-1).
select
    s.month,
    s.format,
    s.cutoff,
    s.pokemon_showdown_id                   as smogon_pokemon,
    pm.pokemon_id,
    im.item_id,
    s.weight,
    s.weight / w.pokemon_weight             as usage_share
from {{ ref('stg_smogon__items') }} s
join {{ ref('int_smogon__pokemon_weights') }} w using (month, format, cutoff, pokemon_showdown_id)
join {{ ref('int_smogon__pokemon_map') }} pm on pm.smogon_showdown_id = s.pokemon_showdown_id
join {{ ref('int_smogon__item_map') }} im on im.smogon_showdown_id = s.item_showdown_id
