-- One row per nature, with the stat it raises and lowers (both null for neutral
-- natures such as Hardy or Serious).
select
    nature_id,
    nature_name,
    increased_stat,
    decreased_stat
from {{ ref('stg_pokeapi__natures') }}
