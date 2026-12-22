-- Each Pokémon as it was in each generation we have formats for: types, base stats, whether it
-- was fully evolved, and images. Clefable is Normal in Gen 3 and Fairy in Gen 9; Magneton was fully evolved
-- until Magnezone arrived in Gen 4. dim_pokemon holds the current version.
--
-- PokeAPI stores past types and stats as "valid through generation N", so generation G uses the
-- earliest entry with N >= G, or today's value if there is none. A form is listed in every
-- generation, even ones before it existed; join from the facts.
with generations as (
    select distinct generation_id from {{ ref('dim_format') }}
),

past_types as (
    select
        p.id                                        as pokemon_id,
        {{ id_from_url('x.generation__url') }}      as through_generation,
        max(t.type__name) filter (where t.slot = 1) as type_1,
        max(t.type__name) filter (where t.slot = 2) as type_2
    from {{ source('pokeapi', 'pokemon__past_types') }} x
    join {{ source('pokeapi', 'pokemon') }} p on p._dlt_id = x._dlt_parent_id
    join {{ source('pokeapi', 'pokemon__past_types__types') }} t on t._dlt_parent_id = x._dlt_id
    group by all
),

types_then as (
    select g.generation_id, t.pokemon_id, t.type_1, t.type_2
    from generations g
    join past_types t on t.through_generation >= g.generation_id
    qualify row_number() over (partition by g.generation_id, t.pokemon_id order by t.through_generation) = 1
),

past_stats as (
    select
        p.id                                        as pokemon_id,
        {{ id_from_url('x.generation__url') }}      as through_generation,
        s.stat__name                                as stat_name,
        s.base_stat
    from {{ source('pokeapi', 'pokemon__past_stats') }} x
    join {{ source('pokeapi', 'pokemon') }} p on p._dlt_id = x._dlt_parent_id
    join {{ source('pokeapi', 'pokemon__past_stats__stats') }} s on s._dlt_parent_id = x._dlt_id
),

-- Each stat on its own: an entry lists only the stats that changed after that generation.
stats_then as (
    select
        generation_id, pokemon_id,
        {% for stat in ['hp', 'attack', 'defense', 'special-attack', 'special-defense', 'speed'] %}
        max(base_stat) filter (where stat_name = '{{ stat }}') as {{ stat | replace('-', '_') }}{{ ',' if not loop.last }}
        {% endfor %}
    from (
        select g.generation_id, s.*
        from generations g
        join past_stats s on s.through_generation >= g.generation_id
        qualify row_number() over (partition by g.generation_id, s.pokemon_id, s.stat_name order by s.through_generation) = 1
    )
    group by all
),

-- The first generation in which something evolves from each species.
evolutions as (
    select evolves_from_species_name as species_name, min(generation_id) as first_evolution_generation
    from {{ ref('stg_pokeapi__species') }}
    where evolves_from_species_name is not null
    group by all
)

select
    d.pokemon_id,
    g.generation_id,
    d.pokemon_name,
    coalesce(t.type_1, d.type_1)                    as type_1,
    -- A past entry with no second type means there was none: don't fall back to today's.
    case when t.pokemon_id is not null then t.type_2 else d.type_2 end as type_2,
    coalesce(s.hp, d.hp)                            as hp,
    coalesce(s.attack, d.attack)                    as attack,
    coalesce(s.defense, d.defense)                  as defense,
    coalesce(s.special_attack, d.special_attack)    as special_attack,
    coalesce(s.special_defense, d.special_defense)  as special_defense,
    coalesce(s.speed, d.speed)                      as speed,
    coalesce(s.hp, d.hp) + coalesce(s.attack, d.attack) + coalesce(s.defense, d.defense)
        + coalesce(s.special_attack, d.special_attack) + coalesce(s.special_defense, d.special_defense)
        + coalesce(s.speed, d.speed)                as base_stat_total,
    coalesce(e.first_evolution_generation > g.generation_id, true) as is_fully_evolved,
    -- Gen 3 formats show the pixel art of their time (Emerald) for both the small and the large image.
    case when g.generation_id = 3 then coalesce(i.emerald_sprite_url, d.sprite_url) else d.sprite_url end    as sprite_url,
    case when g.generation_id = 3 then coalesce(i.emerald_sprite_url, d.artwork_url) else d.artwork_url end  as artwork_url
from {{ ref('dim_pokemon') }} d
cross join generations g
left join types_then t on t.pokemon_id = d.pokemon_id and t.generation_id = g.generation_id
left join stats_then s on s.pokemon_id = d.pokemon_id and s.generation_id = g.generation_id
join {{ ref('stg_pokeapi__pokemon') }} i on i.pokemon_id = d.pokemon_id
left join evolutions e on e.species_name = d.species_name
