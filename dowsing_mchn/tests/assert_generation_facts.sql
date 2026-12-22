-- Known facts about past generations, so a change in how PokeAPI stores history (or in how we read
-- it) fails the build instead of quietly giving a 2003 format today's rules. Only checks the
-- generations that are loaded. Returns the facts that don't hold.
with pokemon as (
    select generation_id, pokemon_name || ' is ' || type_1 || coalesce('/' || type_2, '') as fact from {{ ref('dim_pokemon_generation') }}
    union all
    select generation_id, pokemon_name || ' has ' || special_defense || ' SpD' from {{ ref('dim_pokemon_generation') }}
    union all
    select generation_id, pokemon_name || ' fully evolved: ' || is_fully_evolved from {{ ref('dim_pokemon_generation') }}
    union all
    select generation_id, move_name || ' is ' || type_name || ' ' || damage_class from {{ ref('dim_move_generation') }}
    union all
    select generation_id, move_name || ' has ' || power || ' power' from {{ ref('dim_move_generation') }}
    union all
    select generation_id, attacking_type || ' into ' || defending_type || ' x' || damage_multiplier::double from {{ ref('rpt_type_chart') }}
),

expected (generation_id, fact) as (
    values
        (3, 'clefable is normal'),            (9, 'clefable is fairy'),
        (3, 'gardevoir is psychic'),          (9, 'gardevoir is psychic/fairy'),
        (3, 'alakazam has 85 SpD'),           (9, 'alakazam has 95 SpD'),
        (3, 'magneton fully evolved: true'),  (9, 'magneton fully evolved: false'),
        (3, 'shadow-ball is ghost physical'), (9, 'shadow-ball is ghost special'),
        (3, 'crunch is dark special'),        (9, 'crunch is dark physical'),
        (3, 'knock-off has 20 power'),        (9, 'knock-off has 65 power'),
        (3, 'bite is dark special'),          (3, 'hidden-power-bug is bug physical'),
        (3, 'ghost into steel x0.5'),         (9, 'ghost into steel x1.0'),
        (3, 'dark into steel x0.5'),          (9, 'fairy into dragon x2.0'),
        (3, 'ground into flying x0.0')
)

select e.*
from expected e
where e.generation_id in (select generation_id from {{ ref('dim_format') }})
  and not exists (select 1 from pokemon p where p.generation_id = e.generation_id and p.fact = e.fact)
