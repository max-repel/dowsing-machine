select
    month,
    format,
    cutoff,
    {{ to_showdown_id('pokemon') }}     as pokemon_showdown_id,
    item                                as item_showdown_id,   -- already a Showdown ID
    weight
from {{ source('smogon', 'smogon_items') }}
where item <> 'nothing'   -- no held item
