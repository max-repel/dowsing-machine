-- Presentation table for the app: one row per Pokémon x move x month x format x cutoff,
-- with names joined in and ranks precomputed, so a question like "Dragonite's top moves
-- in gen9ou" is a plain filter:
--   where smogon_pokemon = 'dragonite' and format = 'gen9ou' and cutoff = 1695 and move_rank <= 4
--
-- Built only from marts (facts + dims). Definitions such as usage_share live in
-- fct_moves_monthly; this model only reshapes them for reading.
select
    f.month,
    f.format,
    f.cutoff,
    f.smogon_pokemon,                       -- Showdown ID; keeps Arceus forms apart
    f.pokemon_id,
    p.pokemon_name,
    u.usage_rate                            as pokemon_usage_rate,
    u.usage_rank                            as pokemon_usage_rank,
    f.move_id,
    m.move_name,
    m.type_name                             as move_type,           -- as of the format's generation
    m.damage_class                          as move_damage_class,
    f.usage_share,                          -- share of this Pokémon's teams running the move
    -- row_number, not rank: ties get distinct ranks (broken by name), so
    -- "move_rank <= 4" always returns exactly 4 moves.
    row_number() over (
        partition by f.month, f.format, f.cutoff, f.smogon_pokemon
        order by f.usage_share desc, m.move_name
    )                                       as move_rank
from {{ ref('fct_moves_monthly') }} f
join {{ ref('dim_format') }} d using (format)
join {{ ref('dim_move_generation') }} m using (move_id, generation_id)
join {{ ref('dim_pokemon') }} p using (pokemon_id)
left join {{ ref('fct_usage_monthly') }} u
    on  u.month = f.month
    and u.format = f.format
    and u.cutoff = f.cutoff
    and u.smogon_pokemon = f.smogon_pokemon
-- Stored sorted by the app's filter columns: DuckDB keeps min/max per block of rows
-- (zone maps), so a query for one Pokémon reads only the few blocks that hold it
-- instead of the whole table. Grouping similar rows also compresses better.
order by f.format, f.cutoff, f.smogon_pokemon, f.month, move_rank
