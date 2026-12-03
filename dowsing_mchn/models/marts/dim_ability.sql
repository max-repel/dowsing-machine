select
    ability_id,
    ability_name,
    generation_id,
    short_effect
from {{ ref('stg_pokeapi__abilities') }}
where is_main_series
