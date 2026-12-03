-- Base stats, one row per Pokémon per stat (6 per Pokémon).
select
    p.id            as pokemon_id,
    s.stat__name    as stat_name,
    s.base_stat,
    s.effort        as ev_yield
from {{ source('pokeapi', 'pokemon__stats') }} s
join {{ source('pokeapi', 'pokemon') }} p on s._dlt_parent_id = p._dlt_id
