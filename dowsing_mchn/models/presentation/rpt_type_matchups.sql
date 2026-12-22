-- Presentation table for the app's "Weak to / Resists / Immune to" lists: the full 18 x 18
-- type chart, one row per attacking type x defending type.
--   where defending_type in ('dragon', 'flying'), then multiply per attacking_type
--
-- stg_pokeapi__type_efficacy only lists the non-neutral pairs; here the missing ones are
-- filled in as 1x, so a reader doesn't have to know that. Reads staging directly because the
-- type chart is reference data with no mart of its own.
with types as (
    select distinct defending_type as type_name
    from {{ ref('stg_pokeapi__type_efficacy') }}
)

select
    a.type_name                             as attacking_type,
    d.type_name                             as defending_type,
    coalesce(e.damage_multiplier, 1.0)      as damage_multiplier
from types a
cross join types d
left join {{ ref('stg_pokeapi__type_efficacy') }} e
    on  e.attacking_type = a.type_name
    and e.defending_type = d.type_name
order by attacking_type, defending_type
