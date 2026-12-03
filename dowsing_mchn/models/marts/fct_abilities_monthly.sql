-- Abilities, per Pokémon, month, format and cutoff.
-- usage_share = share of that Pokémon's teams using the ability (adds up to 1, except where
-- Showdown logged its "No Ability" placeholder, left out here: 11 Champions Megas in June 2026).
select
    s.month,
    s.format,
    s.cutoff,
    s.pokemon_showdown_id                   as smogon_pokemon,
    pm.pokemon_id,
    am.ability_id,
    s.weight,
    s.weight / w.pokemon_weight             as usage_share
from {{ ref('stg_smogon__abilities') }} s
join {{ ref('int_smogon__pokemon_weights') }} w using (month, format, cutoff, pokemon_showdown_id)
join {{ ref('int_smogon__pokemon_map') }} pm on pm.smogon_showdown_id = s.pokemon_showdown_id
join {{ ref('int_smogon__ability_map') }} am on am.smogon_showdown_id = s.ability_showdown_id
where am.ability_id is not null  -- drops the 'noability' placeholder (see int_smogon__ability_map)
