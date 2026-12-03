select
    month,
    format,
    cutoff,
    {{ to_showdown_id('pokemon') }}     as pokemon_showdown_id,
    tera_type,
    weight
from {{ source('smogon', 'smogon_tera_types') }}
