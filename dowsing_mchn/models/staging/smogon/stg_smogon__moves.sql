select
    month,
    format,
    cutoff,
    {{ to_showdown_id('pokemon') }}     as pokemon_showdown_id,
    move                                as move_showdown_id,   -- already a Showdown ID
    weight
from {{ source('smogon', 'smogon_moves') }}
where move <> ''   -- empty move slot
