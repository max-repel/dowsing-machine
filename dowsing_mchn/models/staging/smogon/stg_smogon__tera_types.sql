select
    month,
    format,
    cutoff,
    {{ to_showdown_id('pokemon') }}     as pokemon_showdown_id,
    tera_type,
    weight
from {{ source('smogon', 'smogon_tera_types') }}
-- Pokémon Champions has no Terastallization: Smogon lists every team as 'nothing'.
-- Dropping it leaves those formats without Tera rows, like Gen 9 months before 2024-08.
-- Terastallization only exists in Gen 9, but old formats have a few stray rows (Smogon's default).
where tera_type != 'nothing'
  and format like 'gen9%'
