-- One row per Pokémon per month, format and cutoff.
select
    month,
    format,
    cutoff,
    pokemon                             as smogon_pokemon_name,
    {{ to_showdown_id('pokemon') }}     as pokemon_showdown_id,
    raw_count,                          -- teams that used it (unweighted)
    usage                   as usage_rate,  -- weighted share of teams, 0-1
    viability_players,                  -- players who used it
    viability_gxe_top,                  -- GXE of the best of those players
    viability_gxe_99,                   -- 99th-percentile GXE
    viability_gxe_95                    -- 95th-percentile GXE
from {{ source('smogon', 'smogon_usage') }}
