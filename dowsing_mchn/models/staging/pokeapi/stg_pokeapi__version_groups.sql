select
    id                                      as version_group_id,
    name                                    as version_group_name,   -- scarlet-violet
    "order"                                 as release_order,
    {{ id_from_url('generation__url') }}    as generation_id
from {{ source('pokeapi', 'version_group') }}
