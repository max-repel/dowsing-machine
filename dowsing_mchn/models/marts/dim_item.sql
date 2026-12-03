select
    item_id,
    item_name,
    category,
    fling_power,
    sprite_url
from {{ ref('stg_pokeapi__items') }}
