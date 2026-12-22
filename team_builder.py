"""The team builder's scoring: given a few Pokémon, which one should join them?

Plain functions on DataFrames, with no Streamlit and no SQL, so they can be tested and explained
on their own. The heavy work (pair statistics) is already done by dbt; this only adds up rows of
`presentation.rpt_team_members` and `presentation.rpt_team_pairs`.

A candidate gets four scores, each turned into a 0-1 percentile among all candidates:
  coverage - does it have the upper hand against the threats the team has no answer to?
  synergy  - do players already pair it with these Pokémon more than its popularity explains?
  types    - does it resist the attacking types the team is weak to?
  roles    - does it bring something the team lacks (Stealth Rock, hazard removal, ...)?
The weights are a judgment call, not fitted: Smogon publishes no team results to fit them to.
"""

import numpy as np
import pandas as pd

TEAM_SIZE = 6
# The first pick is about finding good partners; the last ones are about patching what's missing.
# Weights slide from the first set (one Pokémon) to the second (choosing the sixth).
WEIGHTS = {"coverage": 0.40, "synergy": 0.25, "types": 0.20, "roles": 0.15}
WEIGHTS_LAST = {"coverage": 0.20, "synergy": 0.15, "types": 0.30, "roles": 0.35}

# Where two Pokémon met too rarely for real data, estimate the matchup from types alone: this
# much edge per doubling of type advantage (best own-type attack each way). The average slope on
# pairs that do have data in OU, UU, Ubers and RU (0.065-0.092; correlation about 0.4).
TYPE_EDGE = 0.075

# role -> (column, share or number of moves that fully counts as filling it)
ROLES = {
    "Stealth Rock": ("rocks_share", 0.5),
    "Hazard removal": ("removal_share", 0.5),
    "Pivoting": ("pivot_share", 0.5),
    "Physical attacker": ("physical_moves", 2.0),
    "Special attacker": ("special_moves", 2.0),
}
# Stealth Rock and U-turn arrived in Gen 4. Before that, Spikes was the only entry hazard.
ROLES_BEFORE_GEN_4 = {
    "Spikes": ("spikes_share", 0.5),
    **{role: spec for role, spec in ROLES.items() if role not in ("Stealth Rock", "Pivoting")},
}
FILLED = 0.6  # a role counts as covered from this much of the full amount


def roles_for(generation: int) -> dict:
    return ROLES if generation >= 4 else ROLES_BEFORE_GEN_4


def types_of(row) -> list[str]:
    return [t for t in (row["type_1"], row["type_2"]) if isinstance(t, str)]


def defence_table(members: pd.DataFrame, chart: pd.DataFrame) -> pd.DataFrame:
    """Damage multiplier of every attacking type (columns) on every Pokémon (rows)."""
    return pd.DataFrame(
        {mon: chart[types_of(row)].prod(axis=1) for mon, row in members.iterrows()}
    ).T


def edges(members: pd.DataFrame, pairs: pd.DataFrame, defence: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Matchup edge of every Pokémon (rows) against every threat (columns), and which are real data."""
    known = pairs.pivot(index="smogon_pokemon", columns="other_pokemon", values="matchup_edge").reindex(members.index)

    def reach(attacker: str, targets: pd.Index) -> np.ndarray:
        """log2 of the best own-type multiplier; an immunity counts as a quarter, not minus infinity."""
        best = defence.loc[targets, types_of(members.loc[attacker])].max(axis=1)
        return np.log2(best.clip(lower=0.25).to_numpy(dtype=float))

    out = np.vstack([reach(m, known.columns) for m in members.index])
    back = np.vstack([reach(t, members.index) for t in known.columns]).T
    guess = pd.DataFrame((out - back) * TYPE_EDGE, index=known.index, columns=known.columns)
    return known.fillna(guess), known.notna()


def role_fill(members: pd.DataFrame, roles: dict = ROLES) -> pd.DataFrame:
    return pd.DataFrame({role: (members[col] / full).clip(upper=1) for role, (col, full) in roles.items()})


def type_balance(team: list[str], defence: pd.DataFrame) -> pd.DataFrame:
    """Per attacking type: how many team members are weak to it, and how many resist it."""
    rows = defence.loc[team]
    return pd.DataFrame({"weak": (rows > 1).sum(), "resist": (rows < 1).sum()})


def team_answers(team: list[str], edge: pd.DataFrame, usage: pd.Series) -> pd.DataFrame:
    """The team's best member against each threat, worst problems first."""
    against = edge.loc[team]
    df = pd.DataFrame({"best": against.max(), "answer": against.idxmax(), "usage": usage.reindex(edge.columns)})
    df["problem"] = (-df["best"]).clip(lower=0) * df["usage"]
    return df.sort_values("problem", ascending=False)


def suggest(team: list[str], members: pd.DataFrame, pairs: pd.DataFrame, chart: pd.DataFrame,
            min_usage: float = 0.01, roles: dict = ROLES) -> pd.DataFrame:
    """Every legal candidate with its four scores and the total, best first."""
    defence = defence_table(members, chart)
    edge, _ = edges(members, pairs, defence)
    usage = members["usage_rate"]
    taken = set(members.loc[team, "species_name"])
    pool = members[(usage >= min_usage) & ~members["species_name"].isin(taken) & members.index.isin(edge.columns)].index

    answers = team_answers(team, edge, usage)
    # Coverage: how much the candidate improves the team's best matchup against each threat,
    # up to "even", counting popular threats more.
    before = answers["best"].reindex(edge.columns)
    after = edge.loc[pool].clip(lower=before, axis=1)
    coverage = ((after.clip(upper=0) - before.clip(upper=0)) * answers["usage"].reindex(edge.columns)).sum(axis=1)
    # Ties (nothing left to fix) and overall strength: a little credit for good matchups anyway.
    coverage += 0.25 * (edge.loc[pool] * answers["usage"].reindex(edge.columns)).sum(axis=1)

    lift = pairs[pairs["smogon_pokemon"].isin(team)].pivot(index="other_pokemon", columns="smogon_pokemon", values="teammate_lift")
    synergy = np.log2(lift.reindex(pool)).clip(-2, 2).mean(axis=1)

    # Types: +1 for resisting a type more members are weak to than resist, -1 for sharing the
    # weakness, scaled by how lopsided it is and how common that type is among the threats.
    balance = type_balance(team, defence)
    exposed = (balance["weak"] - balance["resist"]).clip(lower=0)
    common = pd.Series({t: usage[(members["type_1"] == t) | (members["type_2"] == t)].sum() for t in defence.columns})
    side = np.sign(1 - defence.loc[pool])
    types = (side * exposed * common).sum(axis=1)

    fill = role_fill(members, roles)
    missing = (1 - fill.loc[team].max()).clip(lower=0)
    role_score = (fill.loc[pool] * missing).sum(axis=1)

    scores = pd.DataFrame({"coverage": coverage, "synergy": synergy, "types": types, "roles": role_score})
    ranks = scores.rank(pct=True)
    late = (len(team) - 1) / (TEAM_SIZE - 2)
    ranks["total"] = sum(ranks[k] * ((1 - late) * w + late * WEIGHTS_LAST[k]) for k, w in WEIGHTS.items())
    return ranks.sort_values("total", ascending=False)
