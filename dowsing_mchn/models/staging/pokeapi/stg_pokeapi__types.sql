select
    id                                      as type_id,
    name                                    as type_name,
    {{ id_from_url('generation__url') }}    as generation_id
from {{ source('pokeapi', 'type') }}
