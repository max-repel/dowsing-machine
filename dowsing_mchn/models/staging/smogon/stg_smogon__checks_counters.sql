-- How well counter_ handles pokemon_ when they meet.
select
    month,
    format,
    cutoff,
    {{ to_showdown_id('pokemon') }}     as pokemon_showdown_id,
    {{ to_showdown_id('counter') }}     as counter_showdown_id,
    matchups,                           -- times they met (rating-weighted above cutoff 0)
    ko_or_switch_rate,                  -- share where the counter KO'd it or forced it out
    std_dev,                            -- standard deviation of ko_or_switch_rate
    ko_or_switch_rate - 4 * std_dev     as smogon_score   -- how Smogon ranks counters
from {{ source('smogon', 'smogon_checks_counters') }}
where counter <> 'empty'
