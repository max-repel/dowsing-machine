-- One row per month, format and rating cutoff (one chaos file).
select
    month,
    format,
    cutoff,
    cast(regexp_extract(format, '^gen(\d+)', 1) as integer)  as generation_id,
    regexp_replace(format, '^gen\d+', '')                    as tier,           -- ou, vgc2025regh, ...
    format like 'gen%vgc%'                                   as is_vgc,
    num_battles,
    cutoff_deviation,
    team_type
from {{ source('smogon', 'smogon_formats') }}
