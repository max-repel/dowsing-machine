with effect as (
    select _dlt_parent_id, short_effect
    from {{ source('pokeapi', 'move__effect_entries') }}
    where language__name = 'en'
    -- Some moves (e.g. scale-shot) list the English entry twice; keep the first.
    qualify row_number() over (partition by _dlt_parent_id order by _dlt_list_idx) = 1
)

select
    m.id                                    as move_id,
    m.name                                  as move_name,
    {{ to_showdown_id('m.name') }}          as showdown_id,
    m.type__name                            as type_name,
    m.damage_class__name                    as damage_class,   -- physical / special / status
    m.power,
    m.accuracy,
    m.pp,
    m.priority,
    m.effect_chance,
    m.target__name                          as target,
    {{ id_from_url('m.generation__url') }}  as generation_id,
    e.short_effect
from {{ source('pokeapi', 'move') }} m
left join effect e on e._dlt_parent_id = m._dlt_id
