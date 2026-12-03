-- One row per species (Landorus), with its default form (landorus-incarnate).
with default_form as (
    select _dlt_parent_id, pokemon__name as default_pokemon_name
    from {{ source('pokeapi', 'pokemon_species__varieties') }}
    where is_default
)

select
    s.id                                        as species_id,
    s.name                                      as species_name,
    {{ to_showdown_id('s.name') }}              as showdown_id,
    d.default_pokemon_name,
    {{ id_from_url('s.generation__url') }}      as generation_id,
    s.is_legendary,
    s.is_mythical,
    s.is_baby,
    s.evolves_from_species__name                as evolves_from_species_name,
    {{ id_from_url('s.evolution_chain__url') }} as evolution_chain_id,
    s.capture_rate,
    s.gender_rate                               -- chance of female in eighths; -1 = genderless
from {{ source('pokeapi', 'pokemon_species') }} s
left join default_form d on d._dlt_parent_id = s._dlt_id
