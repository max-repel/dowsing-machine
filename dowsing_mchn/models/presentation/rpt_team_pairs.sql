-- Presentation table for the team builder: how each Pokémon does with, and against, every
-- reasonably common one. One row per format x cutoff x Pokémon x other Pokémon, latest month.
--   where format = 'gen9ou' and cutoff = 1695 and smogon_pokemon in ('sudowoodo', 'dragonite')
--
-- "Other" is limited to Pokémon on at least var('min_team_candidate_usage') of teams: those are
-- the threats worth planning for and the partners worth suggesting. Unlike the app's teammates and
-- counters tables, which keep each Pokémon's top few, a team builder needs the whole grid.
--
-- Small samples are pulled toward "nothing special" by adding imaginary neutral data
-- (var('team_prior_teams') teams, var('team_prior_matchups') matchups): 4 shared teams where
-- 1 was expected is not yet a real x4 synergy.
with members as (
    select * from {{ ref('rpt_team_members') }}
),

usage as (
    select format, cutoff, smogon_pokemon, usage_rate
    from {{ ref('fct_usage_monthly') }}
    where month = (select max(month) from members)
),

grid as (
    select
        a.month, a.format, a.cutoff, a.smogon_pokemon, a.data_cutoff, a.teams,
        b.smogon_pokemon                    as other_pokemon
    from members a
    join members b
        on  b.format = a.format
        and b.cutoff = a.cutoff
        and b.usage_rate >= {{ var('min_team_candidate_usage') }}
        and b.species_name != a.species_name
),

counters as (
    select format, cutoff, smogon_pokemon, smogon_counter, matchups, ko_or_switch_rate
    from {{ ref('fct_checks_counters_monthly') }}
    where month = (select max(month) from members)
),

-- The typical rate in each format and cutoff: what "neutral" means.
baseline as (
    select format, cutoff, sum(matchups * ko_or_switch_rate) / sum(matchups) as rate
    from counters
    group by all
),

-- Per pair: the chosen cutoff's rate, or cutoff 0's if the pair met too rarely there (Smogon
-- needs 20 matchups). Null = unknown at both.
pressure as (
    select
        g.format, g.cutoff,
        g.smogon_counter, g.smogon_pokemon,
        g.matchups,
        (g.matchups * g.ko_or_switch_rate + {{ var('team_prior_matchups') }} * b.rate)
            / (g.matchups + {{ var('team_prior_matchups') }}) - b.rate as edge
    from (
        select c.format, f.cutoff, c.smogon_pokemon, c.smogon_counter, c.cutoff as source_cutoff, c.matchups, c.ko_or_switch_rate
        from counters c
        join (select distinct format, cutoff from members) f
            on f.format = c.format and c.cutoff in (f.cutoff, 0)
        qualify row_number() over (
            partition by c.format, f.cutoff, c.smogon_pokemon, c.smogon_counter
            order by c.cutoff desc
        ) = 1
    ) g
    join baseline b on b.format = g.format and b.cutoff = g.source_cutoff
),

teammates as (
    select format, cutoff, smogon_pokemon, smogon_teammate, weight, usage_share
    from {{ ref('fct_teammates_monthly') }}
    where month = (select max(month) from members)
)

select
    g.month,
    g.format,
    g.cutoff,
    g.smogon_pokemon,
    g.other_pokemon,
    coalesce(t.usage_share, 0)              as teammate_share,  -- 0 also covers pairs under 1%, dropped upstream
    -- how many times more often they are paired than their usage alone predicts
    (coalesce(t.weight, 0) + {{ var('team_prior_teams') }})
        / (g.teams * coalesce(u.usage_rate, 0) + {{ var('team_prior_teams') }}) as teammate_lift,
    -- how much more often than usual this Pokémon KOs the other or forces it out, minus the
    -- reverse. Above 0 = it has the upper hand. Null = they met too rarely to say.
    case when won.edge is null and lost.edge is null then null
         else coalesce(won.edge, 0) - coalesce(lost.edge, 0) end as matchup_edge,
    coalesce(won.matchups, lost.matchups)   as matchups
from grid g
left join teammates t
    on t.format = g.format and t.cutoff = g.data_cutoff and t.smogon_pokemon = g.smogon_pokemon and t.smogon_teammate = g.other_pokemon
left join usage u
    on u.format = g.format and u.cutoff = g.data_cutoff and u.smogon_pokemon = g.other_pokemon
left join pressure won
    on won.format = g.format and won.cutoff = g.cutoff and won.smogon_counter = g.smogon_pokemon and won.smogon_pokemon = g.other_pokemon
left join pressure lost
    on lost.format = g.format and lost.cutoff = g.cutoff and lost.smogon_counter = g.other_pokemon and lost.smogon_pokemon = g.smogon_pokemon
order by g.format, g.cutoff, g.smogon_pokemon, g.other_pokemon
