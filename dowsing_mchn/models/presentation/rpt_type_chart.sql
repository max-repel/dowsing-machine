-- Presentation table for the app's "Weak to / Resists / Immune to" lists and the team builder: the
-- full type chart of every generation we have formats for, one row per attacking x defending type.
--   where generation_id = 3 and defending_type in ('dragon', 'flying'), then multiply per attacking_type
--
-- The chart changed over time (Steel resisted Ghost and Dark until Gen 5; Fairy arrived in Gen 6).
-- PokeAPI lists a type's old relations as "valid through generation N", in full. Neutral pairs are
-- filled in as 1x, so a reader doesn't have to know they're missing. Reads the source and staging
-- directly because the type chart is reference data with no mart of its own.
{% set relations = {'double_damage_from': 2.0, 'half_damage_from': 0.5, 'no_damage_from': 0.0} %}
with generations as (
    select distinct generation_id from {{ ref('dim_format') }}
),

types as (
    select g.generation_id, t.type_name
    from generations g
    cross join (select distinct defending_type as type_name from {{ ref('stg_pokeapi__type_efficacy') }}) t
    join (select name, {{ id_from_url('generation__url') }} as introduced from {{ source('pokeapi', 'type') }}) i
        on i.name = t.type_name and i.introduced <= g.generation_id
),

past as (
    select
        t.name                                      as defending_type,
        x._dlt_id                                   as past_id,
        {{ id_from_url('x.generation__url') }}      as through_generation
    from {{ source('pokeapi', 'type__past_damage_relations') }} x
    join {{ source('pokeapi', 'type') }} t on t._dlt_id = x._dlt_parent_id
),

-- The old entry that applies to each defending type in each generation, if any.
applies as (
    select g.generation_id, p.defending_type, p.past_id
    from generations g
    join past p on p.through_generation >= g.generation_id
    qualify row_number() over (partition by g.generation_id, p.defending_type order by p.through_generation) = 1
),

past_multipliers as (
    {% for relation, multiplier in relations.items() %}
    select _dlt_parent_id as past_id, name as attacking_type, {{ multiplier }} as damage_multiplier
    from {{ source('pokeapi', 'type__past_damage_relations__damage_relations__' ~ relation) }}
    {% if not loop.last %}union all{% endif %}
    {% endfor %}
)

select
    a.generation_id,
    a.type_name                             as attacking_type,
    d.type_name                             as defending_type,
    case when p.past_id is not null then coalesce(o.damage_multiplier, 1.0)
         else coalesce(e.damage_multiplier, 1.0) end as damage_multiplier
from types a
join types d using (generation_id)
left join applies p on p.generation_id = a.generation_id and p.defending_type = d.type_name
left join past_multipliers o on o.past_id = p.past_id and o.attacking_type = a.type_name
left join {{ ref('stg_pokeapi__type_efficacy') }} e on e.attacking_type = a.type_name and e.defending_type = d.type_name
order by a.generation_id, attacking_type, defending_type
