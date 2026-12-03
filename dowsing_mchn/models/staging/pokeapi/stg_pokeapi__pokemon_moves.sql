-- Learnsets: how each Pokémon learns each move, per game (version group).
-- ~670k rows; filter on version_group_name for one game, e.g. 'scarlet-violet'.
select
    p.id                                    as pokemon_id,
    {{ id_from_url('m.move__url') }}        as move_id,
    m.move__name                            as move_name,
    d.version_group__name                   as version_group_name,
    d.move_learn_method__name               as learn_method,
    d.level_learned_at
from {{ source('pokeapi', 'pokemon__moves__version_group_details') }} d
join {{ source('pokeapi', 'pokemon__moves') }} m on d._dlt_parent_id = m._dlt_id
join {{ source('pokeapi', 'pokemon') }} p on m._dlt_parent_id = p._dlt_id
