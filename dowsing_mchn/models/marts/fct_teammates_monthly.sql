-- Teammates, per Pokémon, month, format and cutoff. Directional: the share for
-- (A, B) is the share of A's teams that include B, which differs from (B, A).
-- Only pairs at or above var('min_teammate_share') are kept (30M of 103M rows at 1%);
-- the full data is in stg_smogon__teammates.
select
    s.month,
    s.format,
    s.cutoff,
    s.pokemon_showdown_id                   as smogon_pokemon,
    pm.pokemon_id,
    s.teammate_showdown_id                  as smogon_teammate,
    tm.pokemon_id                           as teammate_pokemon_id,
    s.weight,
    s.weight / w.pokemon_weight             as usage_share
from {{ ref('stg_smogon__teammates') }} s
join {{ ref('int_smogon__pokemon_weights') }} w using (month, format, cutoff, pokemon_showdown_id)
join {{ ref('int_smogon__pokemon_map') }} pm on pm.smogon_showdown_id = s.pokemon_showdown_id
join {{ ref('int_smogon__pokemon_map') }} tm on tm.smogon_showdown_id = s.teammate_showdown_id
where s.weight / w.pokemon_weight >= {{ var('min_teammate_share') }}
