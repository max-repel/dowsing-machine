# dowsing-machine

[![dbt build](https://github.com/max-repel/dowsing-machine/actions/workflows/dbt-build.yml/badge.svg)](https://github.com/max-repel/dowsing-machine/actions/workflows/dbt-build.yml)

An ELT pipeline and warehouse for competitive Pokémon analytics. It loads
[PokeAPI](https://pokeapi.co/) game data and [Smogon's monthly usage statistics](https://www.smogon.com/stats/)
into DuckDB with **dlt**, then models them with **dbt** into a tested star schema that
answers questions like:

- How have Dragonite's moves and items changed in Gen 9 OU since 2022?
- When something new catches on, do top players use it first?
- What do top-rated players use that the average player doesn't?

**[Try the live app](https://dowsing-mchn.streamlit.app/)**: pick any Gen 9 format or Gen 3 OU, a rating cutoff and Pokémon. Every screenshot below links to its view in the app.

| | |
|---|---|
| **Sources** | PokeAPI (REST, 12 endpoints) · Smogon chaos JSON (monthly) |
| **Coverage** | Gen 9, Nov 2022 – Nov 2026 (49 months), 25 formats (OU, Ubers, UU, RU, NU, PU, ZU, LC, VGC regulations incl. Pokémon Champions), all rating cutoffs. Plus Gen 3 OU since Mar 2015 (141 months), with the types, stats and type chart of its time |
| **Scale** | 116M raw teammate rows · 22.4M move rows · 1,351 Pokémon forms |
| **Stack** | Python · dlt · DuckDB · dbt-core · Apache Arrow · Dagster · Streamlit · MotherDuck |
| **Models / tests** | 61 dbt models · 177 data tests |

[![The Streamlit app: Dragonite's current set in Gen 9 OU and what changed over the past year](docs/app.png)](https://dowsing-mchn.streamlit.app/?format=gen9ou&cutoff=1695&pokemon=dragonite&show=moves)

*The app (`app.py`, [live here](https://dowsing-mchn.streamlit.app/?format=gen9ou&cutoff=1695&pokemon=dragonite&show=moves)): pick a format, rating cutoff and Pokémon to see what it runs now, what changed over the past year,
its best partners and biggest threats, and then the month-by-month history of every part of the set.
A second page gives a whole format's month at a glance, a third builds a team around any Pokémon,
a fourth scouts an opponent's team, and a fifth checks whether Pokédex trivia has anything to do with usage. Here, Dragonite's Tera Blast went from 29% of
teams to none in a year (it disappears from Smogon's files in May 2026), and Tera Flying went with it.*

## Example: Dragonite in Gen 9 OU

One filter on a presentation table:

```sql
select month, move_name, usage_share
from presentation.rpt_pokemon_moves_monthly
where smogon_pokemon = 'dragonite' and format = 'gen9ou' and cutoff = 1695
  and move_rank <= 3
order by month, move_rank;
```

Dragon Dance, Earthquake and Extreme Speed are Dragonite's top 3 moves in all 49 months, but how
often they're used changes a lot:

| Share of Dragonite teams | Sep 2023 | Jun 2025 | Nov 2026 |
|---|---|---|---|
| Extreme Speed | 94.6% | 52.0% | 69.4% |
| Tera Blast | not in top 8 | 32.4% | not in top 8 |
| Roost | 32.4% | 38.5% | 46.8% |

Extreme Speed lost almost half its share in 2025 as players gave it up for Tera Blast coverage, then
partly recovered. Item data shows the same kind of shifts: Heavy-Duty Boots fell from ~82% to ~55%,
and Loaded Dice entered the top 3 in May 2024. The
[research article](#research-do-top-players-set-the-meta) below looks at who makes shifts like these first.

## A format at a glance

The **Format overview** page shows one month of a format: the top three, how many battles were played
and how varied the teams were, the 20 most used Pokémon (each with its past year as a small line),
and the biggest risers and fallers since the month before. In Gen 9 OU in November 2026, Roaring Moon jumped from 2% to 25% of teams, by far the
biggest riser. A jump that size usually means a tier or ban change rather than a trend, and its line
in the top 20 agrees: absent for most of the year, then straight up. Click any Pokémon to open its page.

[![The Format overview page: Gen 9 OU's top 20 and biggest risers and fallers in November 2026](docs/app_overview.png)](https://dowsing-mchn.streamlit.app/format?format=gen9ou&cutoff=1695&month=2026-11)

Below that, the page looks at how teams are built: what the top of the ladder picks that everyone else
doesn't (Zamazenta is on 27% of teams there, against 14% overall), which pairs appear together far more
often than their usage predicts (Ninetales and Walking Wake, 15 times as often: a sun team), which types
teams carry, and the speed tiers.

[![Team building in Gen 9 OU: strong players' picks, pairs that go together, types per team and speed tiers](docs/app_teams.png)](https://dowsing-mchn.streamlit.app/format?format=gen9ou&cutoff=1695&month=2026-11)

**Power creep:** the page also asks whether newer Pokémon take more than their fair share. In November
2026, Pokémon introduced in Gen 9 filled 47% of Gen 9 OU's team slots while making up 18% of the fully
evolved Pokémon anyone used there: 2.7 times their share. In ZU, the lowest regular tier, it's the
other way round (5% of slots, about half their share). Regional forms count as the generation that
added them, so Galarian Slowking is Gen 8, not Gen 2.

[![Power creep in Gen 9 OU: share of team slots by the generation each Pokémon was introduced in](docs/app_creep.png)](https://dowsing-mchn.streamlit.app/format?format=gen9ou&cutoff=1695&month=2026-11)

**Predictability:** guess the most common option every time, and how often are you right? In November
2026 (Gen 9 OU, rating cutoff 1695), Ninetales is the easiest Pokémon to read: its item is Heat Rock 99% of the
time. Great Tusk, the most used, is one of the hardest: the best guess at its item is right 28% of the
time. Each Pokémon's page shows its own numbers. Parts the game decides (Mega Stones, Ogerpon's
masks) don't count, and only Pokémon with at least 50 players are ranked, because a "100% predictable" set
is often one person's team.

## Team builder: start from a favorite

Pick any Pokémon, even one nobody uses, and the **Team builder** page suggests who should join it and
why, until the team has six. Each suggestion gets four scores:

| Score | Question |
|---|---|
| **Coverage** | Does it have the upper hand against popular Pokémon the team has no answer to? |
| **Synergy** | Do players already pair it with these Pokémon more than its popularity explains? |
| **Types** | Does it resist the attacking types the team is weak to? |
| **Roles** | Does it add something missing: Stealth Rock, hazard removal, pivoting, a physical or special attacker? |

[![The Team builder page suggesting partners for Sudowoodo in Gen 9 OU](docs/app_team_builder.png)](https://dowsing-mchn.streamlit.app/team?format=gen9ou&cutoff=1695&team=sudowoodo)

Early picks favor good partners and later ones favor filling gaps. With fixed weights, always taking the
top suggestion could end in a team of six attackers. Sliding the weights raised the share of finished OU
teams covering all five roles from 21% to 86% (29 starting Pokémon).

It's a guide, not a win predictor: Smogon publishes no team results, so the weights are a judgment
call. As a check, the scores without synergy were compared with who players really pair up, and they agreed only
weakly (average rank correlation of 0.04 to 0.18, depending on the tier). It covers singles formats only.

## Scout: what are they probably running?

Enter or paste an opponent's team, and the **Scout** page shows each Pokémon's most likely moves, item, Tera type
and Speed, what usually beats it, and which jobs (Stealth Rock, hazard removal...) it might do. Add your own team
to see who outspeeds whom and how the two match up.

[![The Scout page: likely sets for six Pokémon in Gen 9 OU](docs/app_scout.png)](https://dowsing-mchn.streamlit.app/scout?format=gen9ou&cutoff=1695&opp=greattusk,gholdengo,kingambit,dragapult,ogerponwellspring,slowkinggalar)

These are likelihoods from last month's usage, not a prediction of who wins. Smogon doesn't publish results, or
which items go with which moves, so each percentage stands alone. Matchups come from how often each Pokémon
KOs the other or forces it out; pairs that rarely met are estimated from types and shown faded. Singles only.

## Weird stats: does it matter if it's pink?

The warehouse joins every Pokédex fact to every month of usage, so it can answer questions nobody
needed answered. The **Weird stats** page compares usage across twelve traits, such as color, body
shape, egg group, catch rate and first letter, in any format and rating cutoff.

[![The Weird stats page: usage by Pokédex color in Gen 9 OU](docs/app_weird.png)](https://dowsing-mchn.streamlit.app/weird?format=gen9ou&cutoff=1695&trait=color)

In Gen 9 OU, pink Pokémon get used 1.6 times as much as average. But usage is so lopsided that almost
any grouping has a "winner", so each result comes with a permutation test: deal the same usage out at
random 2,000 times and count how often the gaps come out at least as big. For color that's 89% of the
time, so it's luck. In Ubers, Pokémon over 300 kg get used 5.5 times as much as average, and random
deals match that less than 0.1% of the time. That still doesn't make
weight the reason: legendaries account for 95% of the heavy group's usage.

*(Fully evolved Pokémon, December 2025 to November 2026, rating cutoff 1695 in OU and 1630 in Ubers.
All forms of a species count as one.)*

## More from the app

Each view below is one link (click a screenshot to open it in the app): the app keeps its selection in the URL, for example
`?format=gen9ou&cutoff=1695&pokemon=zapdos&show=natures&top=4`. All are Gen 9 OU at the 1695
cutoff, except teammates, which shows Pokémon Champions VGC at 1630.

**Items: Landorus-Therian switched to Rocky Helmet.** Rocky Helmet rose from 18% to 87% of
Landorus-T teams between May 2023 and April 2024, while Leftovers fell from 49% to almost nothing.
Choice Scarf has been climbing in 2026 (up to 41% in September).

[![Landorus-Therian's items over time](docs/app_items.png)](https://dowsing-mchn.streamlit.app/?format=gen9ou&cutoff=1695&pokemon=landorustherian&show=items)

**Abilities: Cinderace stopped being an automatic Libero pick.** Libero was on 99% of
Cinderace in December 2022. By July 2023 Blaze was on 63%, and since then the two have swung
between roughly 25% and 75% each.

[![Cinderace's abilities over time](docs/app_abilities.png)](https://dowsing-mchn.streamlit.app/?format=gen9ou&cutoff=1695&pokemon=cinderace&show=abilities)

**Tera types: Garchomp leaned into Tera Ghost.** Tera Ghost went from 29% to 64% of Garchomp teams
between August 2024 and August 2026, and Tera Poison went from nothing to 26% in 2026.
Smogon's stats only include Tera types from August 2024, so the chart starts there.

[![Garchomp's Tera types over time](docs/app_tera.png)](https://dowsing-mchn.streamlit.app/?format=gen9ou&cutoff=1695&pokemon=garchomp&show=tera)

**Natures: Zapdos went from offensive to defensive.** Timid (fast, offensive) was on 82% of Zapdos
in August 2023; by September 2024 Bold (physically defensive) was on 80%, and Bold has stayed ahead
ever since.

[![Zapdos's natures over time](docs/app_natures.png)](https://dowsing-mchn.streamlit.app/?format=gen9ou&cutoff=1695&pokemon=zapdos&show=natures&top=4)

**Teammates: Kingambit became Basculegion's partner of choice in Champions VGC.** In June 2026,
the first month of Regulation M-B, Kingambit was Basculegion's third most common partner, on 29%
of its teams. By September it was first, on 65%, ahead of Whimsicott and Garchomp.

[![Basculegion's teammates in Champions VGC 2026 Reg M-B](docs/app_teammates.png)](https://dowsing-mchn.streamlit.app/?format=gen9championsvgc2026regmb&cutoff=1630&pokemon=basculegion&show=teammates)

**Checks and counters: Great Tusk became one of Dragonite's most reliable answers.** Great Tusk
KO'd Dragonite or forced it out in 37% of their matchups in January 2023, and in roughly 50–60%
from mid-2023 on. In November 2026 it was Dragonite's top counter by Smogon's score. Each line
plots the KO-or-switch rate; the four shown are the counters with the best average score over the
range.

[![Dragonite's checks and counters over time](docs/app_counters.png)](https://dowsing-mchn.streamlit.app/?format=gen9ou&cutoff=1695&pokemon=dragonite&show=checks&top=4)

## Research: do top players set the meta?

Gen 3 OU is played with games from the early 2000s, yet what people use in it keeps changing. The
[article](https://max-repel.github.io/dowsing-machine/docs/gen3/)
([notebook](analysis/gen3/gen3.ipynb)) follows Registeel, which went from about 1% of top players'
teams in 2024 to 25.6% in November 2026, then tests the usual explanation, that the best players find
something new and everyone else copies it, on every big shift since 2015.

- **Usually, no.** Across 19 big shifts, top players were ahead by a month or more in 6 and behind in 7.
  On average they were 0.6 months behind (95% interval: 1.9 behind to 0.7 ahead).
- **Registeel is an exception.** Its 2025 jump reached top players about 3 months before the whole
  ladder, and before any rule change that year.
- **The team changed, not the Pokémon.** Its moves stayed much the same, but it left teams with
  Skarmory and Milotic for ones with Tyranitar, Swampert and Salamence.

The method was checked on simulated data with known leads: a steady two-month lead doesn't fit the
real result, but a lead of a month or less could go unseen.

## Research: what makes a Pokémon good?

Slaking has the base stats of a legendary, and almost nobody uses it. This
[article](https://max-repel.github.io/dowsing-machine/docs/good-pokemon/)
([notebook](analysis/good_pokemon/good_pokemon.ipynb)) gives a random forest each Pokémon's stats, types, abilities
and learnable moves, and asks it to predict a year of Gen 9 OU usage for Pokémon it hasn't seen.

- **There's no formula.** All of it together explains 27% of the differences in usage (on a log scale). Last year's
  usage explains 94%, so players agree on what's good; the Pokédex just doesn't show why.
- **New and special Pokémon beat expectations.** Gen 9 debuts get about 3x the usage of older Pokémon with similar
  stats and types. Those with a move no other species learns get about 2x, compared within the same generation.
- **The move itself may not be the reason:** Pokémon that rarely run theirs do just as well.

On simulated data the model finds less than what's really there, so 27% is likely an underestimate. But it would have
scored at least 60% if a few traits decided nearly everything.

## Architecture

```mermaid
graph LR
    subgraph EL["Extract & Load (dlt)"]
        A[PokeAPI REST] -->|load_pokeapi.py<br/>full refresh| R1[(pokeapi_raw)]
        B[Smogon chaos JSON] -->|load_smogon.py<br/>incremental by file,<br/>monthly partitions| R2[(smogon_raw)]
    end

    subgraph T["Transform (dbt)"]
        R1 --> S[staging<br/>views]
        R2 --> S
        S --> I[intermediate<br/>name matching]
        I --> M[marts<br/>star schema]
        M --> P[presentation<br/>wide rpt_* tables]
    end

    P --> APP[Streamlit app<br/>app.py]
    M --> DS[Analysis &<br/>forecasting]
```

Everything lives in one DuckDB file. The raw schemas are left exactly as the sources deliver
them, and all cleanup happens in dbt, so any transformation can be changed and rebuilt without
reloading data.

### Orchestration

[Dagster](https://dagster.io) (open source, run locally) ties the steps together. Every raw table,
dbt model and the MotherDuck copy is an *asset* in one lineage graph, and Smogon's raw tables are
**partitioned by month**, so Dagster shows which months are loaded and a backfill is a range of
partitions.

1. A sensor checks Smogon every 6 hours for files in the latest month that aren't loaded yet, and
   loads that month's partition.
2. When a Smogon load succeeds, a second sensor starts `build_and_publish`: refresh PokeAPI (new
   regulations bring new Pokémon and Megas), `dbt build`, then copy the presentation tables to
   MotherDuck.
3. If a dbt test fails (typically a new Smogon name the alias seed doesn't cover), the run stops
   before publishing, so the hosted app keeps last month's data. Add the alias, re-run from the
   failed step.

The load also flags Gen 9 tier- or VGC-looking formats that are new this month and that the
loader's format regexes don't match, so a new tier or a renamed format isn't skipped silently.

One Smogon table's path through the warehouse, as Dagster draws it (green = materialized):

![Dagster lineage: smogon_moves through staging, intermediate, marts and presentation to the MotherDuck publish](docs/dagster_lineage.png)

Every month since November 2022 is a partition of the Smogon tables:

![Dagster partitions view: 49 monthly partitions of smogon_usage, all materialized](docs/dagster_partitions.png)

A test run of the automation: the sensor finds November's files and loads that month, and the
successful load starts the rebuild and publish (PokeAPI refresh, `dbt build`, copy to MotherDuck):

![Dagster runs: new_smogon_files launches load_smogon_month for 2026-11, then rebuild_after_smogon_load launches build_and_publish](docs/dagster_runs.png)

### Hosting

The hosted app runs on Streamlit Community Cloud and reads from **MotherDuck** (DuckDB in the
cloud), not the local 10 GB warehouse. It only needs the 13 `presentation` tables (~1 GB), so
`publish_motherduck.py` copies just those, keeping their sort order so queries can still skip
data. The app runs the same SQL either way: it connects to MotherDuck when `DOWSING_DB_PATH` is
an `md:` address, with the token kept in Streamlit's secrets, and to the local file otherwise.

## Data model

| Layer | Materialized | What it does |
|---|---|---|
| `staging` | views | One model per raw table: rename, cast, light cleanup. Builds the cross-source join key with `to_showdown_id()` (lowercase alphanumerics). |
| `intermediate` | tables | Resolves Smogon names to PokeAPI IDs for Pokémon, moves, items and abilities. Computes each Pokémon's total weight, the denominator for every share. |
| `marts` | tables | Star schema. Dimensions: `dim_pokemon`, `dim_move`, `dim_item`, `dim_ability`, `dim_nature`, `dim_format`. Facts per month × format × rating cutoff: usage (with rank and month-over-month change), moves, items, abilities, Tera types, natures, teammates, checks & counters, battles per format. |
| `presentation` | tables | Wide `rpt_pokemon_*_monthly` tables for the app (moves, items, abilities, Tera types, natures, teammates, checks & counters): names joined in, ranks precomputed, so every app query is a simple filter. `rpt_pokemon` holds each Pokémon's display name, types, base stats and sprite links for the header; `rpt_format_usage_monthly` every Pokémon's usage, rank and change per month, for the format overview. `rpt_pokemon_spreads_monthly` keeps each Pokémon's most common EV spreads and `rpt_type_chart` the type chart of each generation, and `rpt_pokemon_generations` each Pokémon's types and stats in it. `rpt_team_members` and `rpt_team_pairs` hold the latest month's roles, pairings and matchups for the team builder, and `rpt_pokemon_traits` the Pokédex facts for the Weird stats page. They never redefine a metric, only reshape what the layers below provide. |

## Design decisions

**Full refresh for PokeAPI, incremental for Smogon.** PokeAPI is small, and old records do get
corrected, so reloading it all (~8 min) is simpler and always correct. Incremental-by-ID wouldn't
work anyway: IDs have gaps (alternate forms start at 10001). Smogon publishes immutable files once
a month, so dlt's state remembers which month/format/cutoff files are loaded and only new ones are
downloaded.

**Arrow tables instead of Python dicts.** A single Smogon file produces ~460k rows. Building one
dict per row was over 30× slower than building columnar Arrow tables per file and handing those to
dlt.

**Entity resolution in three steps.** Smogon uses display names ("Landorus", "Urshifu"), PokeAPI
uses form slugs (`landorus-incarnate`, `urshifu-single-strike`). Each name goes through: a seed of
manual aliases → exact Showdown-ID match → the species' default form. A `not_null` test on the
resolved ID fails the build when Smogon introduces a name nothing matches, so the fix (one row in
`seeds/smogon_name_aliases.csv`) is found immediately, not discovered as missing data later.

**Fact grain is Smogon's Pokémon, not PokeAPI's.** All 17 Arceus types map to one PokeAPI Pokémon,
but Smogon tracks them separately. Keying facts on the Smogon name keeps that detail; summing
`usage_rate` gives per-PokeAPI-Pokémon totals when needed.

**Natural string keys.** Showdown IDs like `fluttermane` are kept as join keys instead of integer
surrogates. DuckDB stores strings of 12 bytes or less inline and dictionary-compresses repeated
values, so the join cost is small, and the natural key keeps the Arceus distinction an integer
PokeAPI ID would lose.

**Shares, not raw weights.** Smogon reports rating-weighted counts. Every `usage_share` is the
weight divided by the Pokémon's total weight. Note the totals differ by category: moves sum to ~4
per Pokémon (four per set), items/abilities/natures to 1, teammates to ~5.

**Teammate pairs filtered at 1%.** The raw teammate data has 107M rows. Keeping pairs where at least
1% of a Pokémon's teams include the teammate (`var('min_teammate_share')`) leaves 31M rows, and the
full data stays available in staging.

**Presentation tables keep only what the app can show.** For teammates and checks and counters, the
presentation tables keep every month of each pair that was in the Pokémon's top 10 in at least one
month (`var('rpt_top_partners')`): 17M of 31M teammate rows and 3.8M of 11.8M counter rows. The app
only charts things that were in the top N (8 at most) at some point, so nothing it can draw is lost.
A simpler "top 20 per month" cut would have made lines drop to 0 whenever a partner slipped to
rank 21, even though the 21st partner typically still has a 6% share.

**EV spreads: drop the noise before grouping.** Smogon lists every spread anyone used: 128M rows, most
of them one player's own. Ranking all of them ran out of memory, and only the top few are worth
showing. So the model first drops spreads on under 0.1% of a Pokémon's teams
(`var('min_spread_share')`), then merges those that differ only in where the last 4 EVs went, and keeps
the top 5. It builds in a minute, leaves 2.4M rows, and on a 10M-row sample the shares came out 0.02
points low on average (0.4 at worst) compared with the exact answer.

**The team builder is precomputed pairs plus a small scoring function.** dbt builds one row per Pokémon
× common Pokémon (1.2M rows, latest month only) with how often they're paired and who has the upper hand,
so the app only adds up rows, and every score can be explained. Three problems with sparse data shaped it:

- *Small samples look extreme.* Each pair gets some imaginary neutral data added (`var('team_prior_teams')`,
  `var('team_prior_matchups')`), so a handful of shared teams can't pass for a strong synergy.
- *Favorites can be rare.* Sudowoodo has no usable data at OU's 1695 cutoff, so it falls back to games at all
  ratings, and the page says so.
- *Most pairs outside OU never met often enough.* Those matchups are estimated from types, which track the
  real ones moderately well where both exist (correlation 0.37 to 0.47).

The scoring lives in `team_builder.py`, separate from the page, as plain functions on DataFrames.

**Presentation tables are stored sorted by what the app filters on** (format, cutoff, Pokémon,
month). DuckDB keeps the min and max of each column per block of rows (zone maps), so a query for
one Pokémon skips every block that can't contain it: about 5× faster than the same table in random
order (8 ms vs 40 ms on the 19M-row moves table). Similar rows next to each other also compress
better: the seven tables went from 877 MB to 718 MB as Parquet, which matters for hosting.

**Dagster wraps the scripts instead of replacing them.** The loaders, `dbt build` and the publish
script still run on their own (CI uses them directly); Dagster only calls them as functions.
Dagster over Airflow or cron because it models *data* rather than tasks: monthly partitions match
how Smogon publishes, and dagster-dbt turns every dbt model and test into an asset and check
without listing them twice. The raw assets take their table lists from dbt's source definitions,
so the two can't drift apart. Runs are limited to one at a time, since DuckDB allows one writer.

**Counters are ranked by Smogon's score, not their rate.** A counter's KO-or-switch rate from 20
matchups is noise. Smogon ranks by `rate − 4 × std dev`, and the app picks which counters to chart
by that score averaged over the selected months, so one lucky month doesn't put Golduck above Great
Tusk as a Dragonite counter. The chart still plots the rate, which is easier to read.

## Testing

177 dbt tests, run on every `dbt build`, and in CI on every push and pull request
([workflow](.github/workflows/dbt-build.yml)). CI loads PokeAPI (cached weekly, to go easy on a
free API) plus two months of gen9ou into a fresh DuckDB file, then runs the full `dbt build`.
The two months are February and March 2026, on either side of Smogon's checks-and-counters
format change, so both parsing paths are tested every run.

- `unique` / `not_null` on dimension keys, and composite-key uniqueness on usage, format and all
  presentation tables
- `relationships` tests from facts to their dimensions (moves, items, abilities, natures, usage, formats)
- A custom `value_between` generic test keeping shares in [0, 1]
- A row-count test proving presentation tables neither drop nor duplicate fact rows, and for
  the two filtered ones (teammates, checks and counters), that every top-10 row of the fact is kept
- Tests that are expected to fail occasionally are set to warn, with a threshold. Example: 82 of
  31M teammate rows exceed a share of 1, all for Pokémon used on ≤7 teams (a Smogon weighting
  quirk), so the test warns above 0 and only errors above 1,000.

## Known data quirks

- Smogon's checks-and-counters format changed from a list `[n, p, d]` to a dict `{n, p, d}` in
  March 2026. The loader handles both. Smogon ranks counters by `p − 4d`, stored as `smogon_score`.
- PokeAPI has duplicates to work around: Scale Shot has two English effect entries, and Roseli
  Berry exists as item 723 and 2279.
- PokeAPI can publish a Pokémon before its ability: in December 2026 the three Mega Tatsugiri forms
  pointed to ability 315 before that ability existed in the API. CI caught it on a fresh load. The
  test now warns for a few dangling links and fails only above 20.
- In April 2026 official VGC moved to a new game, Pokémon Champions, and Smogon started a new
  format family for it (`gen9championsvgc2026regma`, ...). Adding it took one regex change in the
  loader, and the tests showed what else needed fixing:
  - Mega Evolution is back, and Smogon lists Megas as their own Pokémon. PokeAPI already had them
    all (Legends Z-A Megas included), except that Smogon writes `Meowstic-F-Mega` where PokeAPI
    has `meowstic-female-mega`. The `not_null` test on the name map failed, and two seed rows fixed it.
  - In June 2026, the first month of Reg M-B, Showdown logged 11 newly legal Megas with
    "No Ability" (its placeholder before their abilities were implemented) on 65–81% of their
    teams. There's no real ability to map that to, so the ability map keeps it as an explicit
    placeholder and the abilities fact leaves it out: those Megas' ability shares add up to less
    than 1 that month. The not-null test exempts only that one name, so any other new unknown
    ability still fails the build.
  - Champions has no Terastallization (Smogon lists every team as Tera "nothing", which staging
    drops), and spreads use Stat Points (max 32 per stat) instead of EVs (max 252), in the same
    `Nature:hp/atk/def/spa/spd/spe` string.
- Big month-over-month jumps (e.g. Roaring Moon from 2.4% to 25%) usually mean a tier or ban
  change, not a trend. Forecasting has to account for this.

## Running it

Requires Python 3.12 (also what CI runs).

```bash
python -m venv .venv && .venv/Scripts/activate   # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

python load_pokeapi.py                          # or a subset: python load_pokeapi.py stat type
python load_smogon.py                           # or a range:  --start 2025-10 --end 2025-10

cd dowsing_mchn && dbt build                    # dbt uses the project's own profiles.yml
cd .. && streamlit run app.py                   # the app, at http://localhost:8501
```

The app (`app.py`) lets you pick a Pokémon, format and rating cutoff. It shows the current set (moves,
items, ability, Tera type, EV spreads) with the change over the past year, partners, threats and type
matchups, then charts how each part changed month by month over any date range. It reads only the
`presentation` tables, with parameterized queries on a read-only connection. The current selection
is kept in the URL, so any view can be shared as a link. The history charts show anything that was in the top N in any month of the range, with its full history, so a set that was popular
for a few months (Tera Blast on Dragonite in 2025) still shows up. Each Pokémon gets a header with
its official artwork and types, and teammates, counters and items show their sprites next to each
chart and in the table view. Images load from PokeAPI's sprite repository on GitHub, so the app
stores no image files.

Each set can be seen over time (one small chart per move, item... or all on one chart), as a
first-vs-last-month bar chart of what changed in the range, or as a table. The Pokémon's usage can
be compared across rating cutoffs (do strong players use it more than everyone else?). The
**Format overview** page shows one month of a format: battles and diversity, the top 20 with
one-year trend lines, risers and fallers, strong players' picks, pairs that go together, types per
team, speed tiers, power creep by generation, the easiest and hardest sets to predict, and a table of every Pokémon (click a row to open its
page). The **Team builder** page suggests partners for one to five Pokémon, the **Scout** page
shows an opponent's likely sets, Speeds and bad matchups, and the **Weird stats** page compares usage by color, egg group, name length and other Pokédex facts.

To refresh the hosted app's data after a `dbt build`, copy the presentation tables to
MotherDuck (needs a MotherDuck token in the environment):

```bash
export MOTHERDUCK_TOKEN=...                     # PowerShell: $env:MOTHERDUCK_TOKEN = "..."
python publish_motherduck.py
```

To run all of it with Dagster instead (UI at http://localhost:3000; leave it running and the
sensors load each new Smogon month, rebuild and publish on their own):

```bash
pip install -r requirements-orchestration.txt
python -m orchestration                         # MOTHERDUCK_TOKEN=... in a .env file for publishing
```

To load or reload months by hand, open the `load_smogon_month` job and pick partitions; a
successful load triggers the rebuild. Run history is kept in `.dagster/`.

DuckDB allows one writer at a time, so close other connections before loading or running dbt.
To browse the data, open the database read-only, for example with DuckDB's UI from an
interactive Python session (the UI stops when the session ends):

```python
import duckdb
con = duckdb.connect("dowsing_machine.duckdb", read_only=True)
con.sql("CALL start_ui()")
```

## Project history

This is the second version of the project.

1. **v1, PostgreSQL:** hand-written Python loaders into a normalized Postgres schema
   (`schema.sql`). I was effectively optimizing an OLTP database for analytical queries.
2. **v1.5, Parquet + DuckDB:** moved storage to Parquet files with DuckDB views for columnar
   performance, and built early dashboards in Apache Superset.
3. **v2, dlt + dbt (current):** replaced the custom loaders with dlt (state, schema handling and
   incremental loading for free) and moved every transformation into dbt, where it's
   version-controlled, documented and tested. The v1 loaders are in this repo's git history.

The rebuild also narrowed the scope to Gen 9 to get the pipeline right first. Gen 3 OU is the
first earlier format to come back; more are on the roadmap.

## Roadmap

- [x] Load PokeAPI and Smogon with dlt; model with dbt (staging → intermediate → marts → presentation)
- [x] Version control, pinned dependencies, Python 3.12
- [x] CI running `dbt build` on a small data sample on every push and pull request
- [x] Orchestration with Dagster: monthly partitions, a sensor for new Smogon months, rebuild and publish
- [ ] Run the orchestration unattended (a scheduled machine or GitHub Actions)
- [x] Local Streamlit app: pick any Pokémon, format, cutoff and date range
- [x] Hosted app: Streamlit Community Cloud, reading the presentation tables from MotherDuck
- [x] Team builder: suggest partners for any Pokémon, with reasons
- [x] Scout: an opponent's likely sets, Speeds and matchups
- [ ] Scout, live: update the guesses as moves and items are revealed (needs battle replays)
- [x] Weird stats: usage by Pokédex trivia, with a permutation test for luck
- [x] Do top players move first? Tested on eleven years of Gen 3 OU ([notebook](analysis/gen3/gen3.ipynb))
- [x] What makes a Pokémon good? Usage against stats, types, abilities and moves ([notebook](analysis/good_pokemon/good_pokemon.ipynb))
- [ ] Follow Registeel's second jump: does the rest of the ladder catch up?
- [ ] Usage forecasting that beats naive baselines and handles tier/ban changes
- [ ] Backfill Gen 8 (from Nov 2019) for more training data
