-- Maps every Smogon move ID to a PokeAPI move_id (alias seed first, then exact Showdown ID).
with smogon_names as (
    select distinct move_showdown_id as showdown_id from {{ ref('stg_smogon__moves') }}
),

moves as (
    select move_id, move_name, showdown_id from {{ ref('stg_pokeapi__moves') }}
),

aliases as (
    select a.smogon_showdown_id, m.move_id
    from {{ ref('smogon_name_aliases') }} a
    join moves m on m.move_name = a.pokeapi_name
    where a.entity = 'move'
)

select
    n.showdown_id                       as smogon_showdown_id,
    coalesce(a.move_id, m.move_id)      as move_id,
    case
        when a.move_id is not null then 'alias'
        when m.move_id is not null then 'exact'
    end                                 as match_method
from smogon_names n
left join aliases a on a.smogon_showdown_id = n.showdown_id
left join moves m on m.showdown_id = n.showdown_id
