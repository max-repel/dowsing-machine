-- Presentation table for the team builder: one row per Pokémon x format x rating cutoff, for the
-- latest month only (you build a team for today's format, not for 2023).
--   where format = 'gen9ou' and cutoff = 1695
--
-- Someone's favorite may be too rare to have usable data at a high cutoff (Sudowoodo at 1695 in
-- OU). Every Pokémon seen at cutoff 0 therefore gets a row at every cutoff, and data_cutoff says
-- where its numbers come from: its own cutoff if it was on at least var('min_team_evidence')
-- (rating-weighted) teams there, otherwise cutoff 0, i.e. all players.
with latest as (
    select * from {{ ref('fct_usage_monthly') }}
    where month = (select max(month) from {{ ref('fct_usage_monthly') }})
),

-- A Pokémon's weighted team count is the sum of its ability weights (each team has one ability).
weights as (
    select month, format, cutoff, smogon_pokemon, sum(weight) as teams
    from {{ ref('fct_abilities_monthly') }}
    where month = (select max(month) from latest)
    group by all
),

members as (
    select
        e.month,
        e.format,
        c.cutoff,
        e.smogon_pokemon,
        coalesce(u.usage_rate, 0)           as usage_rate,      -- 0 = nobody at this cutoff used it
        case when coalesce(w.teams, 0) >= {{ var('min_team_evidence') }} then c.cutoff else 0 end as data_cutoff
    from (select * from latest where cutoff = 0) e
    join (select distinct format, cutoff from latest) c using (format)
    left join latest u  on u.format = e.format and u.cutoff = c.cutoff and u.smogon_pokemon = e.smogon_pokemon
    left join weights w on w.format = e.format and w.cutoff = c.cutoff and w.smogon_pokemon = e.smogon_pokemon
),

-- What a Pokémon does on a team, from the moves it runs. For a role with several moves, the share
-- of the most used one: a set rarely carries two, and Smogon doesn't publish which go together.
roles as (
    select
        f.format, f.cutoff, f.smogon_pokemon,
        coalesce(max(f.usage_share) filter (where m.move_name = 'stealth-rock'), 0) as rocks_share,
        coalesce(max(f.usage_share) filter (where m.move_name = 'spikes'), 0) as spikes_share,
        coalesce(max(f.usage_share) filter (where m.move_name in ('rapid-spin', 'defog', 'mortal-spin', 'tidy-up', 'court-change')), 0) as removal_share,
        coalesce(max(f.usage_share) filter (where m.move_name in ('u-turn', 'volt-switch', 'flip-turn', 'teleport', 'parting-shot', 'chilly-reception')), 0) as pivot_share,
        -- average number of attacking moves of each kind per set
        coalesce(sum(f.usage_share) filter (where m.damage_class = 'physical'), 0) as physical_moves,
        coalesce(sum(f.usage_share) filter (where m.damage_class = 'special'), 0)  as special_moves
    from {{ ref('fct_moves_monthly') }} f
    join {{ ref('dim_format') }} d using (format)
    join {{ ref('dim_move_generation') }} m using (move_id, generation_id)
    where f.month = (select max(month) from latest)
    group by all
)

select
    m.month,
    m.format,
    m.cutoff,
    m.smogon_pokemon,
    p.display_name,
    p.species_name,                         -- Species Clause: one of each per team
    g.type_1,                               -- types and Speed as of the format's generation
    g.type_2,
    g.speed,
    g.sprite_url,
    g.artwork_url,
    m.usage_rate,
    m.data_cutoff,
    w.teams,                                -- rating-weighted teams behind the numbers, at data_cutoff
    coalesce(r.rocks_share, 0)              as rocks_share,
    coalesce(r.spikes_share, 0)             as spikes_share,
    coalesce(r.removal_share, 0)            as removal_share,
    coalesce(r.pivot_share, 0)              as pivot_share,
    coalesce(r.physical_moves, 0)           as physical_moves,
    coalesce(r.special_moves, 0)            as special_moves
from members m
join {{ ref('rpt_pokemon') }} p using (smogon_pokemon)
join {{ ref('dim_format') }} d on d.format = m.format
join {{ ref('rpt_pokemon_generations') }} g on g.smogon_pokemon = m.smogon_pokemon and g.generation_id = d.generation_id
left join weights w on w.format = m.format and w.cutoff = m.data_cutoff and w.smogon_pokemon = m.smogon_pokemon
left join roles r   on r.format = m.format and r.cutoff = m.data_cutoff and r.smogon_pokemon = m.smogon_pokemon
order by m.format, m.cutoff, m.usage_rate desc, m.smogon_pokemon
