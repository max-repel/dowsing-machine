-- Maps every Pokémon name Smogon uses (usage, teammates, counters) to a PokeAPI pokemon_id.
-- Order of preference:
--   1. alias           - seeds/smogon_name_aliases.csv (Indeedee-F -> indeedee-female)
--   2. exact           - same Showdown ID (Great Tusk -> great-tusk)
--   3. species_default - Smogon used the bare species name (Landorus -> landorus-incarnate)
with smogon_names as (
    select distinct pokemon_showdown_id as showdown_id from {{ ref('stg_smogon__usage') }}
    union
    select distinct teammate_showdown_id from {{ ref('stg_smogon__teammates') }}
    union
    select distinct counter_showdown_id from {{ ref('stg_smogon__checks_counters') }}
),

pokemon as (
    select pokemon_id, pokemon_name, showdown_id
    from {{ ref('stg_pokeapi__pokemon') }}
),

aliases as (
    select a.smogon_showdown_id, p.pokemon_id
    from {{ ref('smogon_name_aliases') }} a
    join pokemon p on p.pokemon_name = a.pokeapi_name
    where a.entity = 'pokemon'
),

species_default as (
    select s.showdown_id, p.pokemon_id
    from {{ ref('stg_pokeapi__species') }} s
    join pokemon p on p.pokemon_name = s.default_pokemon_name
)

select
    n.showdown_id                                       as smogon_showdown_id,
    coalesce(a.pokemon_id, p.pokemon_id, sd.pokemon_id) as pokemon_id,
    case
        when a.pokemon_id is not null then 'alias'
        when p.pokemon_id is not null then 'exact'
        when sd.pokemon_id is not null then 'species_default'
    end                                                 as match_method
from smogon_names n
left join aliases a on a.smogon_showdown_id = n.showdown_id
left join pokemon p on p.showdown_id = n.showdown_id
left join species_default sd on sd.showdown_id = n.showdown_id
