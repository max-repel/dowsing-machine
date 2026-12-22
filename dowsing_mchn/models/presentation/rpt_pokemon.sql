-- Presentation table for the app's Pokémon header: one row per Pokémon as Smogon names it
-- (Showdown ID), with display name, types, base stats and image links.
--   where smogon_pokemon = 'charizardmegay'
--
-- Built only from marts. Keyed by smogon_pokemon rather than pokemon_id because several
-- Smogon forms share one PokeAPI Pokémon: all 17 Arceus types map to 'arceus'.
with seen as (
    select distinct smogon_pokemon, pokemon_id
    from {{ ref('fct_usage_monthly') }}
)

select
    s.smogon_pokemon,
    s.pokemon_id,
    {{ smogon_form_name('p.pokemon_name', 's.smogon_pokemon') }} as display_name,
    p.species_name,
    -- PokeAPI lists every Arceus as Normal; the Smogon form name says which plate it holds.
    case
        when p.pokemon_name = 'arceus' and s.smogon_pokemon != 'arceus'
        then substr(s.smogon_pokemon, length('arceus') + 1)
        else p.type_1
    end                                     as type_1,
    case when p.pokemon_name = 'arceus' then null else p.type_2 end as type_2,
    p.hp,
    p.attack,
    p.defense,
    p.special_attack,
    p.special_defense,
    p.speed,
    p.base_stat_total,
    p.is_fully_evolved,
    {{ debut_generation('p.pokemon_name', 'p.generation_id') }} as debut_generation,
    p.sprite_url,                           -- small front sprite (PokeAPI sprites repo on GitHub)
    p.artwork_url                           -- official artwork
from seen s
join {{ ref('dim_pokemon') }} p using (pokemon_id)
order by s.smogon_pokemon
