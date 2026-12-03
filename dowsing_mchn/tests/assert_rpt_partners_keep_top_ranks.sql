-- rpt_pokemon_teammates_monthly and rpt_pokemon_checks_counters_monthly keep only pairs that
-- ranked in the top var('rpt_top_partners') at least once, so their row counts can't be
-- compared to the facts like the other rpt tables. What must hold instead: every fact row
-- ranked in the top N in its month is in the rpt table, once. A lower count means a join
-- to a dim dropped rows; a higher one means a join fanned out. Returns a row per mismatch.
{% set n = var('rpt_top_partners') %}
{% set checks = [
    ('fct_teammates_monthly',       'rpt_pokemon_teammates_monthly',       'usage_share',  'smogon_teammate', 'teammate_rank'),
    ('fct_checks_counters_monthly', 'rpt_pokemon_checks_counters_monthly', 'smogon_score', 'smogon_counter',  'counter_rank'),
] %}

{% for fct, rpt, score, partner, rank in checks %}
select '{{ rpt }}' as model, fct_rows, rpt_rows
from (
    select
        (
            select count(*) from (
                select row_number() over (
                    partition by month, format, cutoff, smogon_pokemon
                    order by {{ score }} desc, {{ partner }}
                ) as rk
                from {{ ref(fct) }}
            )
            where rk <= {{ n }}
        ) as fct_rows,
        (select count(*) from {{ ref(rpt) }} where {{ rank }} <= {{ n }}) as rpt_rows
)
where fct_rows != rpt_rows
{% if not loop.last %}union all{% endif %}
{% endfor %}
