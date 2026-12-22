-- One row per move. Hidden Power is one Normal-type move in PokeAPI, but its type depends on the
-- Pokémon, and Smogon lists each one separately in Gens 2-7 ("hiddenpowerfire"). It is a real
-- choice (Fire hits Steel, Ice hits Dragon), so add a row per type: move_id = 100000 + type ID.
with effect as (
    select _dlt_parent_id, short_effect
    from {{ source('pokeapi', 'move__effect_entries') }}
    where language__name = 'en'
    -- Some moves (e.g. scale-shot) list the English entry twice; keep the first.
    qualify row_number() over (partition by _dlt_parent_id order by _dlt_list_idx) = 1
),

moves as (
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
)

select * from moves

union all by name

select
    m.* replace (
        100000 + t.id                       as move_id,
        m.move_name || '-' || t.name        as move_name,
        m.showdown_id || t.name             as showdown_id,
        t.name                              as type_name
    )
from moves m
cross join {{ source('pokeapi', 'type') }} t
where m.move_name = 'hidden-power'
  -- Hidden Power can't be Normal or Fairy; the rest are not battle types.
  and t.name not in ('normal', 'fairy', 'stellar', 'unknown', 'shadow')
