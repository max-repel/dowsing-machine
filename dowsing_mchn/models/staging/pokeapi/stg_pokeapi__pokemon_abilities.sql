-- Abilities each Pokémon can have; is_hidden marks the hidden ability.
select
    p.id                                    as pokemon_id,
    a.slot,
    {{ id_from_url('a.ability__url') }}     as ability_id,
    a.ability__name                         as ability_name,
    a.is_hidden
from {{ source('pokeapi', 'pokemon__abilities') }} a
join {{ source('pokeapi', 'pokemon') }} p on a._dlt_parent_id = p._dlt_id
