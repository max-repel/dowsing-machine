-- One row per Smogon format (gen9ou, gen9vgc2025regh, ...).
select
    format,
    any_value(generation_id)    as generation_id,
    any_value(tier)             as tier,
    any_value(is_vgc)           as is_vgc,
    min(month)                  as first_month,
    max(month)                  as last_month,
    count(distinct month)       as months_with_stats,
    list(distinct cutoff order by cutoff) as cutoffs
from {{ ref('stg_smogon__formats') }}
group by format
