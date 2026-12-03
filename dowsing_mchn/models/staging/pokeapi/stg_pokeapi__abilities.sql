with effect as (
    select _dlt_parent_id, short_effect
    from {{ source('pokeapi', 'ability__effect_entries') }}
    where language__name = 'en'
    -- Same guard as stg_pokeapi__moves: keep one English entry per ability.
    qualify row_number() over (partition by _dlt_parent_id order by _dlt_list_idx) = 1
)

select
    a.id                                    as ability_id,
    a.name                                  as ability_name,
    {{ to_showdown_id('a.name') }}          as showdown_id,
    a.is_main_series,
    {{ id_from_url('a.generation__url') }}  as generation_id,
    e.short_effect
from {{ source('pokeapi', 'ability') }} a
left join effect e on e._dlt_parent_id = a._dlt_id
