-- Nature and EV spread, parsed from "Jolly:0/252/0/0/4/252".
-- Pokémon Champions formats (gen9champions*) use Stat Points instead of EVs, in the same
-- string format ("Jolly:2/32/0/0/0/32": max 32 per stat, 66 in total), so ev_* holds
-- Stat Points there. Natures work the same way in both.
-- ~117M rows: always filter on month/format/cutoff.
select
    month,
    format,
    cutoff,
    {{ to_showdown_id('pokemon') }}                         as pokemon_showdown_id,
    spread,
    lower(split_part(spread, ':', 1))                       as nature_name,
    {% for stat in ['hp', 'atk', 'def', 'spa', 'spd', 'spe'] %}
    cast(split_part(split_part(spread, ':', 2), '/', {{ loop.index }}) as integer) as ev_{{ stat }},
    {% endfor %}
    weight
from {{ source('smogon', 'smogon_spreads') }}
