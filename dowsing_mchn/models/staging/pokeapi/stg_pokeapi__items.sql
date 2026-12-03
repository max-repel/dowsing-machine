select
    id                              as item_id,
    name                            as item_name,
    {{ to_showdown_id('name') }}    as showdown_id,
    category__name                  as category,
    fling_power,
    sprites__default                as sprite_url
from {{ source('pokeapi', 'item') }}
