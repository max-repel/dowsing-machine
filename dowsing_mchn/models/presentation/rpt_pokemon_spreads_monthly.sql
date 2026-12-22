-- Presentation table for the app: each Pokémon's most common nature + EV spreads per month,
-- format and cutoff. A deliberate subset: the top var('rpt_top_spreads') of each.
--   where smogon_pokemon = 'dragonite' and format = 'gen9ou' and cutoff = 1695 and month = ...
--
-- Three choices keep ~128M raw spreads readable, small and quick to build:
--   - Spreads on under var('min_spread_share') of the Pokémon's teams are dropped first. Most
--     raw rows are one player's own spread; grouping all of them ran out of memory. The cost
--     is that shares come out slightly low (0.02 points on average, 0.4 at worst when measured).
--   - Leftover points are dropped. A 252/252 spread has 4 EVs left, which players put in HP,
--     Def or SpD more or less at random, so "252 Atk / 4 SpD / 252 Spe" and "252 Atk / 4 Def /
--     252 Spe" are one spread here. Any stat with 4 EVs or fewer counts as 0. Champions
--     formats use Stat Points (max 32), where the leftover is 2.
--   - Only the top few are kept; the long tail is in stg_smogon__spreads.
-- Reads staging directly: no mart holds full spreads (fct_natures_monthly sums them by
-- nature). usage_share has the same denominator as every other fact, the Pokémon's weight.
{% set stats = ['hp', 'atk', 'def', 'spa', 'spd', 'spe'] %}

with merged as (
    select
        month,
        format,
        cutoff,
        pokemon_showdown_id,
        nature_name,
        {% for stat in stats %}
        case
            when ev_{{ stat }} <= case when format like 'gen9champions%' then 2 else 4 end then 0
            else ev_{{ stat }}
        end                                 as ev_{{ stat }},
        {% endfor %}
        sum(s.weight / w.pokemon_weight)    as usage_share
    from {{ ref('stg_smogon__spreads') }} s
    join {{ ref('int_smogon__pokemon_weights') }} w using (month, format, cutoff, pokemon_showdown_id)
    where s.weight >= {{ var('min_spread_share') }} * w.pokemon_weight
    group by all
),

ranked as (
    select
        *,
        -- row_number, not rank: ties get distinct ranks (broken by nature, then EVs).
        row_number() over (
            partition by month, format, cutoff, pokemon_showdown_id
            order by usage_share desc, nature_name{% for stat in stats %}, ev_{{ stat }}{% endfor %}
        )                                   as spread_rank
    from merged
    qualify spread_rank <= {{ var('rpt_top_spreads') }}
)

select
    month,
    format,
    cutoff,
    pokemon_showdown_id                     as smogon_pokemon,
    nature_name,
    {% for stat in stats %}
    ev_{{ stat }},
    {% endfor %}
    usage_share,
    spread_rank
from ranked
-- Sorted by the app's filter columns, like the other rpt tables (see the moves model).
order by format, cutoff, smogon_pokemon, month, spread_rank
