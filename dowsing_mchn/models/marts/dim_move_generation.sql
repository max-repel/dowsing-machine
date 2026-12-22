-- Each move as it was in each generation we have formats for. dim_move holds the current version.
--
-- Careful: unlike Pokémon, PokeAPI files a move's past value under the version group that CHANGED
-- it (Bite: "normal" under gold-silver, where it became Dark). So generation G uses the earliest
-- entry from a later generation, for each value on its own, or today's value if there is none.
--
-- Until Gen 3, physical or special depended on the move's type; Gen 4 made it a property of the move.
with generations as (
    select distinct generation_id from {{ ref('dim_format') }}
),

past as (
    select
        m.id                                        as move_id,
        v.generation_id                             as changed_in,
        v.version_group_order,
        p.type__name                                as type_name,
        p.power, p.accuracy, p.pp
    from {{ source('pokeapi', 'move__past_values') }} p
    join {{ source('pokeapi', 'move') }} m on m._dlt_id = p._dlt_parent_id
    join (
        select name, "order" as version_group_order, {{ id_from_url('generation__url') }} as generation_id
        from {{ source('pokeapi', 'version_group') }}
    ) v on v.name = p.version_group__name
),

then_values as (
    select
        g.generation_id,
        p.move_id,
        {% for col in ['type_name', 'power', 'accuracy', 'pp'] %}
        arg_min(p.{{ col }}, p.version_group_order) filter (where p.{{ col }} is not null) as {{ col }}{{ ',' if not loop.last }}
        {% endfor %}
    from generations g
    join past p on p.changed_in > g.generation_id
    group by all
),

moves as (
    select
        d.move_id,
        g.generation_id,
        d.move_name,
        coalesce(t.type_name, d.type_name)          as type_name,
        d.damage_class                              as damage_class_now,
        coalesce(t.power, d.power)                  as power,
        coalesce(t.accuracy, d.accuracy)            as accuracy,
        coalesce(t.pp, d.pp)                        as pp,
        d.priority
    from {{ ref('dim_move') }} d
    cross join generations g
    left join then_values t on t.move_id = d.move_id and t.generation_id = g.generation_id
)

select
    move_id,
    generation_id,
    move_name,
    type_name,
    case
        when damage_class_now = 'status' or generation_id > 3 then damage_class_now
        when type_name in ('fire', 'water', 'grass', 'electric', 'ice', 'psychic', 'dragon', 'dark') then 'special'
        else 'physical'
    end                                             as damage_class,
    power,
    accuracy,
    pp,
    priority
from moves
