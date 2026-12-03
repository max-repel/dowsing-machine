-- One row per format, rating cutoff and month: how much was played.
select
    f.month,
    f.format,
    f.cutoff,
    f.num_battles,
    count(u.pokemon_showdown_id) as num_pokemon_used
from {{ ref('stg_smogon__formats') }} f
left join {{ ref('stg_smogon__usage') }} u using (month, format, cutoff)
group by all
