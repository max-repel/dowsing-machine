-- Current type chart: damage multiplier when attacking_type hits defending_type.
-- Pairs that aren't listed deal neutral (1x) damage.
{% set relations = {'double_damage_to': 2.0, 'half_damage_to': 0.5, 'no_damage_to': 0.0} %}

{% for relation, multiplier in relations.items() %}
select
    t.name              as attacking_type,
    r.name              as defending_type,
    {{ multiplier }}    as damage_multiplier
from {{ source('pokeapi', 'type__damage_relations__' ~ relation) }} r
join {{ source('pokeapi', 'type') }} t on r._dlt_parent_id = t._dlt_id
{% if not loop.last %}union all{% endif %}
{% endfor %}
