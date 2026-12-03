-- Maps every Smogon ability ID to a PokeAPI ability_id (alias seed first, then exact Showdown ID).
-- 'noability' is Showdown's "No Ability" placeholder, not a real ability: in June 2026 (Pokémon
-- Champions Reg M-B's first month) Showdown logged it for 11 newly legal Megas before their
-- abilities were implemented. It stays here with a null ability_id (match_method 'placeholder')
-- and fct_abilities_monthly leaves it out.
with smogon_names as (
    select distinct ability_showdown_id as showdown_id from {{ ref('stg_smogon__abilities') }}
),

abilities as (
    select ability_id, ability_name, showdown_id from {{ ref('stg_pokeapi__abilities') }}
),

aliases as (
    select a.smogon_showdown_id, ab.ability_id
    from {{ ref('smogon_name_aliases') }} a
    join abilities ab on ab.ability_name = a.pokeapi_name
    where a.entity = 'ability'
)

select
    n.showdown_id                           as smogon_showdown_id,
    coalesce(a.ability_id, ab.ability_id)   as ability_id,
    case
        when a.ability_id is not null then 'alias'
        when ab.ability_id is not null then 'exact'
        when n.showdown_id = 'noability' then 'placeholder'
    end                                     as match_method
from smogon_names n
left join aliases a on a.smogon_showdown_id = n.showdown_id
left join abilities ab on ab.showdown_id = n.showdown_id
