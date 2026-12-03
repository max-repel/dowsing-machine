-- Presentation tables must have exactly one row per fact row. A lower count means an
-- inner join to a dim dropped rows; a higher one means a join fanned out. Returns a row
-- (= test failure) for each model whose count differs from its fact table.
{% set pairs = [
    ('fct_moves_monthly',      'rpt_pokemon_moves_monthly'),
    ('fct_items_monthly',      'rpt_pokemon_items_monthly'),
    ('fct_abilities_monthly',  'rpt_pokemon_abilities_monthly'),
    ('fct_tera_types_monthly', 'rpt_pokemon_tera_types_monthly'),
    ('fct_natures_monthly',    'rpt_pokemon_natures_monthly'),
    ('fct_usage_monthly',      'rpt_format_usage_monthly'),
] %}

{% for fct, rpt in pairs %}
select '{{ rpt }}' as model, fct_rows, rpt_rows
from (
    select
        (select count(*) from {{ ref(fct) }}) as fct_rows,
        (select count(*) from {{ ref(rpt) }}) as rpt_rows
)
where fct_rows != rpt_rows
{% if not loop.last %}union all{% endif %}
{% endfor %}
