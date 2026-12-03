-- Tera types, per Pokémon, month, format and cutoff (Gen 9 only).
-- usage_share = share of that Pokémon's teams using the Tera type (adds up to 1).
select
    s.month,
    s.format,
    s.cutoff,
    s.pokemon_showdown_id                   as smogon_pokemon,
    pm.pokemon_id,
    s.tera_type,
    s.weight,
    s.weight / w.pokemon_weight             as usage_share
from {{ ref('stg_smogon__tera_types') }} s
join {{ ref('int_smogon__pokemon_weights') }} w using (month, format, cutoff, pokemon_showdown_id)
join {{ ref('int_smogon__pokemon_map') }} pm on pm.smogon_showdown_id = s.pokemon_showdown_id
