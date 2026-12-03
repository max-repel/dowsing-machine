select
    move_id,
    move_name,
    type_name,
    damage_class,
    power,
    accuracy,
    pp,
    priority,
    effect_chance,
    target,
    generation_id,
    short_effect
from {{ ref('stg_pokeapi__moves') }}
