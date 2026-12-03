-- How well each counter handles each Pokémon, per month, format and cutoff.
-- Rank counters by smogon_score (ko_or_switch_rate - 4 * std_dev), as Smogon does.
select
    s.month,
    s.format,
    s.cutoff,
    s.pokemon_showdown_id                   as smogon_pokemon,
    pm.pokemon_id,
    s.counter_showdown_id                   as smogon_counter,
    cm.pokemon_id                           as counter_pokemon_id,
    s.matchups,
    s.ko_or_switch_rate,
    s.std_dev,
    s.smogon_score
from {{ ref('stg_smogon__checks_counters') }} s
join {{ ref('int_smogon__pokemon_map') }} pm on pm.smogon_showdown_id = s.pokemon_showdown_id
join {{ ref('int_smogon__pokemon_map') }} cm on cm.smogon_showdown_id = s.counter_showdown_id
