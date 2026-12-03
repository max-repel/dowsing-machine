-- Current typing, one row per Pokémon per type slot (1 or 2).
select
    p.id            as pokemon_id,
    t.slot,
    t.type__name    as type_name
from {{ source('pokeapi', 'pokemon__types') }} t
join {{ source('pokeapi', 'pokemon') }} p on t._dlt_parent_id = p._dlt_id
