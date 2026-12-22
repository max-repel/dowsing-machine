-- Presentation table for the app: types, base stats and images of every Pokémon in each generation it has
-- been used in. rpt_pokemon has what doesn't depend on the generation (names), plus today's
-- types, stats and images.
--   where smogon_pokemon = 'clefable' and generation_id = 3
with seen as (
    select distinct u.smogon_pokemon, u.pokemon_id, f.generation_id
    from {{ ref('fct_usage_monthly') }} u
    join {{ ref('dim_format') }} f using (format)
)

select
    s.smogon_pokemon,
    s.generation_id,
    -- rpt_pokemon already gives Arceus forms their plate's type.
    case when g.pokemon_name = 'arceus' then p.type_1 else g.type_1 end as type_1,
    case when g.pokemon_name = 'arceus' then null else g.type_2 end     as type_2,
    g.hp,
    g.attack,
    g.defense,
    g.special_attack,
    g.special_defense,
    g.speed,
    g.base_stat_total,
    g.is_fully_evolved,
    g.sprite_url,
    g.artwork_url
from seen s
join {{ ref('dim_pokemon_generation') }} g using (pokemon_id, generation_id)
join {{ ref('rpt_pokemon') }} p using (smogon_pokemon)
order by s.smogon_pokemon, s.generation_id
