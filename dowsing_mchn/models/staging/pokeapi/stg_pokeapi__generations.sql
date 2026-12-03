select
    id                  as generation_id,
    name                as generation_name,   -- generation-ix
    main_region__name   as main_region
from {{ source('pokeapi', 'generation') }}
