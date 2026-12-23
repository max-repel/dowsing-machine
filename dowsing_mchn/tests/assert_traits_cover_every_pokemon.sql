-- Every Pokémon has every trait, except the ones PokeAPI leaves out on purpose (habitats stop at
-- Gen 3) or may not have recorded yet (measurements of new forms). Catches a trait whose
-- `case` or join silently drops Pokémon. Returns the missing pairs.
with traits as (
    select distinct trait from {{ ref('rpt_pokemon_traits') }}
    where trait not in ('habitat', 'weight', 'height')
)

select p.smogon_pokemon, t.trait
from {{ ref('rpt_pokemon') }} p
cross join traits t
left join {{ ref('rpt_pokemon_traits') }} r using (smogon_pokemon, trait)
where r.value is null
