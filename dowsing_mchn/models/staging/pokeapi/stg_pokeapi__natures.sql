-- Neutral natures (Hardy, Docile, ...) have no increased/decreased stat.
select
    id                          as nature_id,
    name                        as nature_name,
    increased_stat__name        as increased_stat,
    decreased_stat__name        as decreased_stat
from {{ source('pokeapi', 'nature') }}
