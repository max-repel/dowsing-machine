-- Presentation table for the app: one row per Pokémon x counter x month x format x cutoff,
-- with names joined in and ranks precomputed, so the app can just filter:
--   where smogon_pokemon = 'dragonite' and format = 'gen9ou' and cutoff = 1695 and counter_rank <= 3
--
-- Built only from marts. counter_rank follows Smogon: by smogon_score (ko_or_switch_rate
-- - 4 * std_dev), which favours counters with many matchups over lucky small samples.
-- Like rpt_pokemon_teammates_monthly, a subset of its fact: every month of every
-- (Pokémon, counter) pair that ranked in the top var('rpt_top_partners') at least once.
with ranked as (
    select
        f.*,
        row_number() over (
            partition by f.month, f.format, f.cutoff, f.smogon_pokemon
            order by f.smogon_score desc, f.smogon_counter
        ) as counter_rank
    from {{ ref('fct_checks_counters_monthly') }} f
),

kept as (
    select *
    from ranked
    qualify min(counter_rank) over (
        partition by format, cutoff, smogon_pokemon, smogon_counter
    ) <= {{ var('rpt_top_partners') }}
)

select
    k.month,
    k.format,
    k.cutoff,
    k.smogon_pokemon,                       -- Showdown ID; keeps Arceus forms apart
    k.pokemon_id,
    p.pokemon_name,
    u.usage_rate                            as pokemon_usage_rate,
    u.usage_rank                            as pokemon_usage_rank,
    k.smogon_counter,
    k.counter_pokemon_id,
    {{ smogon_form_name('c.pokemon_name', 'k.smogon_counter') }} as counter_name,
    c.sprite_url                            as counter_sprite_url,
    k.matchups,                             -- rating-weighted matchups between the two
    k.ko_or_switch_rate,                    -- share of those where the counter KO'd or forced out this Pokémon
    k.std_dev,
    k.smogon_score,
    k.counter_rank
from kept k
join {{ ref('dim_pokemon') }} p on p.pokemon_id = k.pokemon_id
join {{ ref('dim_format') }} d on d.format = k.format
join {{ ref('dim_pokemon_generation') }} c on c.pokemon_id = k.counter_pokemon_id and c.generation_id = d.generation_id
left join {{ ref('fct_usage_monthly') }} u
    on  u.month = k.month
    and u.format = k.format
    and u.cutoff = k.cutoff
    and u.smogon_pokemon = k.smogon_pokemon
-- Stored sorted by the app's filter columns: DuckDB keeps min/max per block of rows
-- (zone maps), so a query for one Pokémon reads only the few blocks that hold it
-- instead of the whole table. Grouping similar rows also compresses better.
order by k.format, k.cutoff, k.smogon_pokemon, k.month, counter_rank
