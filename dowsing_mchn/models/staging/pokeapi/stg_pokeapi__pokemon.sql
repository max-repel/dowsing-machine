-- One row per Pokémon form (landorus-incarnate, landorus-therian, ...).
select
    id                                              as pokemon_id,
    name                                            as pokemon_name,
    {{ to_showdown_id('name') }}                    as showdown_id,
    species__name                                   as species_name,
    {{ id_from_url('species__url') }}               as species_id,
    is_default,
    height                                          as height_dm,
    weight                                          as weight_hg,
    base_experience,
    sprites__front_default                          as sprite_url,
    sprites__other__showdown__front_default         as showdown_sprite_url,
    sprites__other__official_artwork__front_default as artwork_url,
    sprites__versions__generation_iii__emerald__front_default as emerald_sprite_url   -- Gens 1-3 only
from {{ source('pokeapi', 'pokemon') }}
