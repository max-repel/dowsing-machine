-- One row per species per egg group (a species has one or two).
select
    s.id    as species_id,
    e.name  as egg_group_name
from {{ source('pokeapi', 'pokemon_species__egg_groups') }} e
join {{ source('pokeapi', 'pokemon_species') }} s on s._dlt_id = e._dlt_parent_id
