-- Presentation table for the app's Weird stats page: Pokédex facts that shouldn't matter in
-- battle (color, body shape, egg group, first letter...), to compare with usage.
--   where trait = 'color' and value = 'Pink'
--
-- Long format, one row per Pokémon, trait and value, because egg groups can have two values
-- per Pokémon and every trait can then be read by the same query. To add a trait, add a
-- `union all` below and its name to the accepted_values test and to TRAITS in app.py.
-- sort_order puts ordered values (weights, name lengths...) in their natural order; it is
-- null where values have no order, and the app sorts those by usage.
with pokemon as (
    select
        r.smogon_pokemon,
        d.*,
        {{ to_showdown_id('d.species_name') }} as name_letters
    from {{ ref('rpt_pokemon') }} r
    join {{ ref('dim_pokemon') }} d using (pokemon_id)
),

egg_groups as (
    select smogon_pokemon, unnest(egg_groups) as egg_group
    from pokemon
),

traits as (
    select smogon_pokemon, 'color' as trait, {{ title_case('color_name') }} as value, null::integer as sort_order
    from pokemon

    union all
    select smogon_pokemon, 'shape', {{ title_case('shape_name') }}, null
    from pokemon

    union all
    select smogon_pokemon, 'habitat', {{ title_case('habitat_name') }}, null
    from pokemon

    union all
    -- PokeAPI keeps the games' internal names; show the ones players know.
    select
        smogon_pokemon,
        'egg_group',
        case egg_group
            when 'ground' then 'Field'
            when 'plant' then 'Grass'
            when 'humanshape' then 'Human-Like'
            when 'indeterminate' then 'Amorphous'
            when 'no-eggs' then 'Can''t breed'
            when 'water1' then 'Water 1'
            when 'water2' then 'Water 2'
            when 'water3' then 'Water 3'
            else {{ title_case('egg_group') }}
        end,
        null
    from egg_groups

    union all
    select smogon_pokemon, 'gender',
        case
            when gender_rate = -1 then 'No gender'
            when gender_rate = 0 then 'Always male'
            when gender_rate < 4 then 'Mostly male'
            when gender_rate = 4 then 'Even split'
            when gender_rate < 8 then 'Mostly female'
            else 'Always female'
        end,
        case when gender_rate = -1 then 6 when gender_rate = 0 then 1 when gender_rate < 4 then 2
             when gender_rate = 4 then 3 when gender_rate < 8 then 4 else 5 end
    from pokemon

    union all
    -- Catch rate runs from 3 (hardest) to 255 (easiest).
    select smogon_pokemon, 'catch_rate',
        case
            when capture_rate <= 3 then 'Hardest (3)'
            when capture_rate < 45 then 'Hard (4-44)'
            when capture_rate = 45 then 'Standard (45)'
            when capture_rate < 90 then 'Easy (46-89)'
            else 'Easiest (90+)'
        end,
        case when capture_rate <= 3 then 1 when capture_rate < 45 then 2 when capture_rate = 45 then 3
             when capture_rate < 90 then 4 else 5 end
    from pokemon

    union all
    select smogon_pokemon, 'hatch_time',
        case
            when hatch_counter < 20 then 'Under 20 cycles'
            when hatch_counter = 20 then '20 cycles'
            when hatch_counter < 50 then '21-49 cycles'
            else '50+ cycles'
        end,
        case when hatch_counter < 20 then 1 when hatch_counter = 20 then 2 when hatch_counter < 50 then 3 else 4 end
    from pokemon

    union all
    select smogon_pokemon, 'weight',
        case
            when weight_kg < 10 then 'Under 10 kg'
            when weight_kg < 30 then '10-30 kg'
            when weight_kg < 60 then '30-60 kg'
            when weight_kg < 120 then '60-120 kg'
            when weight_kg < 300 then '120-300 kg'
            else '300+ kg'
        end,
        case when weight_kg < 10 then 1 when weight_kg < 30 then 2 when weight_kg < 60 then 3
             when weight_kg < 120 then 4 when weight_kg < 300 then 5 else 6 end
    from pokemon
    where weight_kg > 0     -- 0 = not recorded

    union all
    select smogon_pokemon, 'height',
        case
            when height_m < 0.5 then 'Under 0.5 m'
            when height_m < 1 then '0.5-1 m'
            when height_m < 1.5 then '1-1.5 m'
            when height_m < 2 then '1.5-2 m'
            when height_m < 3 then '2-3 m'
            else '3+ m'
        end,
        case when height_m < 0.5 then 1 when height_m < 1 then 2 when height_m < 1.5 then 3
             when height_m < 2 then 4 when height_m < 3 then 5 else 6 end
    from pokemon
    where height_m > 0

    union all
    select smogon_pokemon, 'first_letter', upper(name_letters[1]), ascii(name_letters[1]) - ascii('a') + 1
    from pokemon

    union all
    select smogon_pokemon, 'name_length',
        case when length(name_letters) <= 5 then '5 or fewer' when length(name_letters) >= 10 then '10 or more'
             else length(name_letters)::varchar end,
        greatest(least(length(name_letters), 10), 5)
    from pokemon

    union all
    select smogon_pokemon, 'status',
        case when is_mythical then 'Mythical' when is_legendary then 'Legendary' else 'Ordinary' end,
        case when is_mythical then 3 when is_legendary then 2 else 1 end
    from pokemon
)

select smogon_pokemon, trait, value, sort_order
from traits
where value is not null     -- habitats exist only for Gen 1-3 species
order by trait, smogon_pokemon
