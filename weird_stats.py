"""Do Pokédex facts (color, first letter...) go with usage? Plain functions on DataFrames, no Streamlit.

Input: one row per species and trait value: species, usage (average share of teams), trait,
value, sort_order. A species can have two values of one trait (egg groups).
"""

import numpy as np
import pandas as pd

# Smaller groups are left out: one popular Pokémon would decide their average.
MIN_GROUP = 5
SHUFFLES = 2000


def compare_groups(df: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    """One trait's groups with their average usage, and how often luck alone does as well.

    Returns (groups, luck). `groups` has value, sort_order, n, average, index (average divided by
    the average of every species with this trait). `luck` is a permutation test's p-value: deal
    the same usage numbers out to the species at random, many times, and count how often the
    groups end up at least as far apart as they really are. It needs no bell-curve assumption,
    which matters because usage is very lopsided: a few Pokémon are everywhere, most nowhere.
    """
    empty = pd.DataFrame(columns=["value", "sort_order", "n", "average", "index"])
    if df.empty:
        return empty, 1.0
    usage = df.groupby("species")["usage"].first()
    # Species x value, 1 where the species is in the group.
    member = pd.crosstab(df["species"], df["value"]).clip(upper=1).loc[usage.index]
    member = member.loc[:, member.sum() >= MIN_GROUP]
    overall = usage.mean()
    if member.shape[1] < 2 or overall == 0:
        return empty, 1.0

    m, u = member.to_numpy(float), usage.to_numpy()
    n = m.sum(axis=0)

    def spread(values: np.ndarray) -> np.ndarray:
        """How far apart the groups are: squared gaps from the overall average, by group size."""
        return (((values @ m) / n - overall) ** 2 * n).sum(axis=-1)

    rng = np.random.default_rng(0)  # fixed seed: the same page always shows the same verdict
    shuffled = rng.permuted(np.tile(u, (SHUFFLES, 1)), axis=1)
    # The tolerance counts exact ties as ties. +1: the real deal is one of the possible ones.
    luck = (1 + (spread(shuffled) >= spread(u) * (1 - 1e-9)).sum()) / (SHUFFLES + 1)

    average = (u @ m) / n
    order = df.groupby("value")["sort_order"].first().reindex(member.columns)
    groups = pd.DataFrame({
        "value": member.columns, "sort_order": order.to_numpy(), "n": n.astype(int),
        "average": average, "index": average / overall,
    })
    # Ordered values (weights, letters) keep their order; the rest go from most to least used.
    by, ascending = ("sort_order", True) if order.notna().all() else ("average", False)
    return groups.sort_values(by, ascending=ascending).reset_index(drop=True), float(luck)


def verdict(luck: float) -> str:
    if luck < 0.01:
        return "Hard to explain by luck"
    if luck < 0.05:
        return "Might be luck"
    return "Probably just luck"
