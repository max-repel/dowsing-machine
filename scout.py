"""Scouting an opponent's team: read a pasted team, work out Speeds, and compare matchups.

Plain functions, with no Streamlit and no SQL, like team_builder.py. Everything here is a likelihood from
last month's usage, not a prediction of who wins: Smogon doesn't publish results.
"""

import re

import numpy as np
import pandas as pd

import team_builder as tb

FASTER = {"timid", "jolly", "hasty", "naive"}
SLOWER = {"brave", "relaxed", "quiet", "sassy"}
SCARF = 1.5  # Choice Scarf's Speed multiplier
# From this much edge, a matchup counts as good (or bad). Edges are differences in KO-or-force-out rate.
CLEAR = 0.10


def showdown_id(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def parse_team(text: str, known) -> tuple[list[str], list[str]]:
    """Pokémon in pasted text, as (Showdown IDs, names that weren't recognized).

    Reads Showdown's team preview ("Great Tusk / Kingambit / ..."), its team export ("Tusky (Great Tusk) (M)
    @ Leftovers" plus lines of details, which are skipped) and plain lists with commas or line breaks.
    """
    known, found, unknown = set(known), [], []
    for line in text.splitlines():
        line = re.sub(r"^.*?\bteam:", "", line.strip(), flags=re.I)  # "Somebody's team: A / B / C"
        if not line or line.startswith(("-", "=")) or ":" in line.replace("Type: Null", "") or line.endswith(" Nature"):
            continue
        for part in re.split(r"[/,]", line):
            part = re.sub(r"\((M|F)\)", "", part.split("@")[0]).strip()
            nickname = re.fullmatch(r".*\(([^()]+)\)", part)
            name = nickname.group(1) if nickname else part
            if not name:
                continue
            # Try the full name, then without its form: "Urshifu-*" and "Gastrodon-East" have no stats of their own.
            options = [showdown_id(name), showdown_id(name.rsplit("-", 1)[0])]
            match = next((o for o in options if o in known), None)
            if match is None:
                unknown.append(name)
            elif match not in found:
                found.append(match)
    return found, unknown


def speed_stat(base: int, nature: str, ev: int, level: int = 100) -> int:
    """The Speed a Pokémon ends up with, assuming a perfect IV of 31 (true of nearly every set but Trick Room's)."""
    stat = (2 * base + 31 + ev // 4) * level // 100 + 5
    return stat * 11 // 10 if nature in FASTER else stat * 9 // 10 if nature in SLOWER else stat


def speed_range(spreads: pd.DataFrame, base: int, level: int = 100) -> dict | None:
    """{usual, usual_share, low, high} from one Pokémon's common spreads (nature_name, ev_spe, usage_share).

    usual: the single most common Speed. low and high: the range that covers all but the slowest
    and fastest 10%.
    """
    if spreads.empty:
        return None
    speeds = pd.Series([speed_stat(int(base), r.nature_name, int(r.ev_spe), level) for r in spreads.itertuples()])
    share = spreads["usage_share"].reset_index(drop=True).groupby(speeds).sum().sort_index()
    share = share / share.sum()
    running = share.cumsum()
    return {
        "usual": int(share.idxmax()), "usual_share": float(share.max()),
        "low": int(running[running >= 0.1 - 1e-9].index[0]), "high": int(running[running >= 0.9 - 1e-9].index[0]),
    }


def matchup_grid(mine: list[str], theirs: list[str], members: pd.DataFrame, pairs: pd.DataFrame,
                 defence: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Edge of each of `mine` (rows) against each of `theirs` (columns), and which come from real battles.

    The pair table only has common Pokémon on its "other" side, so look the pair up both ways round: A's edge over B
    is minus B's edge over A. Pairs that rarely met are estimated from types, as in the team builder.
    """
    def lookup(rows: list[str], cols: list[str]) -> pd.DataFrame:
        part = pairs[pairs["smogon_pokemon"].isin(rows) & pairs["other_pokemon"].isin(cols)]
        return part.pivot(index="smogon_pokemon", columns="other_pokemon", values="matchup_edge").reindex(index=rows, columns=cols).astype(float)

    known = lookup(mine, theirs).fillna(-lookup(theirs, mine).T)

    def reach(attackers: list[str], targets: list[str]) -> np.ndarray:
        """log2 of each attacker's best own-type multiplier; an immunity counts as a quarter."""
        return np.log2(np.vstack([
            defence.loc[targets, tb.types_of(members.loc[a])].max(axis=1).clip(lower=0.25).to_numpy(float) for a in attackers
        ]))

    guess = pd.DataFrame((reach(mine, theirs) - reach(theirs, mine).T) * tb.TYPE_EDGE, index=mine, columns=theirs)
    return known.fillna(guess), known.notna()


def rank_answers(grid: pd.DataFrame, real: pd.DataFrame) -> pd.DataFrame:
    """Candidates by average edge over the whole team. Those with real data on at least half of it
    come first, so a guess from types never outranks evidence."""
    df = pd.DataFrame({"average": grid.mean(axis=1), "known": real.sum(axis=1)})
    df["solid"] = df["known"] * 2 >= grid.shape[1]
    return df.sort_values(["solid", "average"], ascending=False)
