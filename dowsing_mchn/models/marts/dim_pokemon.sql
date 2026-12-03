-- One row per Pokémon form, with everything about it in one place:
-- typing, base stats as columns, abilities, generation, legendary/evolution flags.
with pokemon as (
    select * from {{ ref('stg_pokeapi__pokemon') }}
),

species as (
    select * from {{ ref('stg_pokeapi__species') }}
),

stats as (
    select
        pokemon_id,
        max(base_stat) filter (where stat_name = 'hp')              as hp,
        max(base_stat) filter (where stat_name = 'attack')          as attack,
        max(base_stat) filter (where stat_name = 'defense')         as defense,
        max(base_stat) filter (where stat_name = 'special-attack')  as special_attack,
        max(base_stat) filter (where stat_name = 'special-defense') as special_defense,
        max(base_stat) filter (where stat_name = 'speed')           as speed,
        sum(base_stat)                                              as base_stat_total
    from {{ ref('stg_pokeapi__pokemon_stats') }}
    group by pokemon_id
),

types as (
    select
        pokemon_id,
        max(type_name) filter (where slot = 1) as type_1,
        max(type_name) filter (where slot = 2) as type_2
    from {{ ref('stg_pokeapi__pokemon_types') }}
    group by pokemon_id
),

abilities as (
    select
        pokemon_id,
        max(ability_name) filter (where slot = 1 and not is_hidden) as ability_1,
        max(ability_name) filter (where slot = 2 and not is_hidden) as ability_2,
        max(ability_name) filter (where is_hidden)                  as hidden_ability
    from {{ ref('stg_pokeapi__pokemon_abilities') }}
    group by pokemon_id
),

-- Species that something else evolves from.
pre_evolutions as (
    select distinct evolves_from_species_name as species_name
    from species
    where evolves_from_species_name is not null
)

select
    p.pokemon_id,
    p.pokemon_name,
    p.species_id,
    p.species_name,
    p.is_default                                as is_default_form,
    s.generation_id,
    t.type_1,
    t.type_2,
    st.hp,
    st.attack,
    st.defense,
    st.special_attack,
    st.special_defense,
    st.speed,
    st.base_stat_total,
    a.ability_1,
    a.ability_2,
    a.hidden_ability,
    s.is_legendary,
    s.is_mythical,
    s.evolves_from_species_name,
    pe.species_name is null                     as is_fully_evolved,
    s.evolution_chain_id,
    p.height_dm / 10.0                          as height_m,
    p.weight_hg / 10.0                          as weight_kg,
    p.sprite_url,
    p.showdown_sprite_url,
    p.artwork_url
from pokemon p
left join species s on s.species_id = p.species_id
left join stats st on st.pokemon_id = p.pokemon_id
left join types t on t.pokemon_id = p.pokemon_id
left join abilities a on a.pokemon_id = p.pokemon_id
left join pre_evolutions pe on pe.species_name = p.species_name
