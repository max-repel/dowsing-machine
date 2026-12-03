-- Presentation table for the app: one row per Pokémon x item x month x format x cutoff,
-- with names joined in and ranks precomputed, so the app can just filter:
--   where smogon_pokemon = 'dragonite' and format = 'gen9ou' and cutoff = 1695 and item_rank <= 3
--
-- Built only from marts (facts + dims). Definitions such as usage_share live in
-- fct_items_monthly; this model only reshapes them for reading.
select
    f.month,
    f.format,
    f.cutoff,
    f.smogon_pokemon,                       -- Showdown ID; keeps Arceus forms apart
    f.pokemon_id,
    p.pokemon_name,
    u.usage_rate                            as pokemon_usage_rate,
    u.usage_rank                            as pokemon_usage_rank,
    f.item_id,
    i.item_name,
    i.category                              as item_category,
    i.sprite_url                            as item_sprite_url,
    f.usage_share,                          -- share of this Pokémon's teams holding the item
    -- row_number, not rank: ties get distinct ranks (broken by name), so
    -- "item_rank <= 3" always returns exactly 3 items.
    row_number() over (
        partition by f.month, f.format, f.cutoff, f.smogon_pokemon
        order by f.usage_share desc, i.item_name
    )                                       as item_rank
from {{ ref('fct_items_monthly') }} f
join {{ ref('dim_item') }} i using (item_id)
join {{ ref('dim_pokemon') }} p using (pokemon_id)
left join {{ ref('fct_usage_monthly') }} u
    on  u.month = f.month
    and u.format = f.format
    and u.cutoff = f.cutoff
    and u.smogon_pokemon = f.smogon_pokemon
-- Stored sorted by the app's filter columns: DuckDB keeps min/max per block of rows
-- (zone maps), so a query for one Pokémon reads only the few blocks that hold it
-- instead of the whole table. Grouping similar rows also compresses better.
order by f.format, f.cutoff, f.smogon_pokemon, f.month, item_rank
