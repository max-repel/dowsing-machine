-- Teammate weights, both directions (A->B and B->A) as Smogon reports them.
-- ~103M rows: always filter on month/format/cutoff.
select
    month,
    format,
    cutoff,
    {{ to_showdown_id('pokemon') }}     as pokemon_showdown_id,
    {{ to_showdown_id('teammate') }}    as teammate_showdown_id,
    weight
from {{ source('smogon', 'smogon_teammates') }}
where teammate <> 'empty'   -- empty team slot
