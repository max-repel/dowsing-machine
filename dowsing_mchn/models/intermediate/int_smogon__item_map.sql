-- Maps every Smogon item ID to a PokeAPI item_id (alias seed first, then exact Showdown ID).
with smogon_names as (
    select distinct item_showdown_id as showdown_id from {{ ref('stg_smogon__items') }}
),

items as (
    select item_id, item_name, showdown_id from {{ ref('stg_pokeapi__items') }}
    -- PokeAPI has a few duplicate items (roseli-berry is both 723 and 2279);
    -- use the original, lowest ID.
    qualify row_number() over (partition by showdown_id order by item_id) = 1
),

aliases as (
    select a.smogon_showdown_id, i.item_id
    from {{ ref('smogon_name_aliases') }} a
    join items i on i.item_name = a.pokeapi_name
    where a.entity = 'item'
)

select
    n.showdown_id                       as smogon_showdown_id,
    coalesce(a.item_id, i.item_id)      as item_id,
    case
        when a.item_id is not null then 'alias'
        when i.item_id is not null then 'exact'
    end                                 as match_method
from smogon_names n
left join aliases a on a.smogon_showdown_id = n.showdown_id
left join items i on i.showdown_id = n.showdown_id
