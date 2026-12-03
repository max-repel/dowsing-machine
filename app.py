"""Dowsing Machine: pick a Pokémon, see how its sets changed month by month.

Run from the repo root:
    .venv/Scripts/streamlit.exe run app.py

Reads only the `presentation.rpt_*` tables that dbt builds, through parameterized
queries (no user-written SQL), on a read-only DuckDB connection.
"""

import os
import re

import altair as alt
import duckdb
import pandas as pd
import streamlit as st

DB_PATH = os.environ.get("DOWSING_DB_PATH", "dowsing_machine.duckdb")

# One entry per presentation table. Every rpt table has the same shape: a month x format
# x cutoff x Pokémon grain, one row per thing (move, item, teammate, ...), a value and a
# precomputed per-month rank. Only the column names differ.
#   value     - the number charted: usage_share everywhere except checks and counters
#   pick      - how to choose which things to chart (and their order). Shares: peak share
#               in the range, so something big for only a few months still shows up.
#               Counters: Smogon's score (rate - 4 std devs) averaged over every month in
#               the range, absent months as 0, so a counter that was strong in one month
#               (or met this Pokémon only a few times) doesn't beat the steady ones.
#   measure   - what that number is, for axis titles and tooltips
#   singular  - one thing, for tooltips
#   image     - column with a picture of each thing (sprite or item icon), if the table has one
#   fill_zero - a picked thing missing in a month where the Pokémon has data means "not
#               used" (0) for shares; for counters it means fewer than 20 matchups, i.e.
#               unknown, so those months are left out instead.
# pick is SQL over in_range's pick_value column (= pick_column); it becomes pick_score.
SHARE = {"value": "usage_share", "pick_column": "usage_share", "pick": "max(pick_value)", "measure": "Share of teams", "fill_zero": True, "image": None}
CATEGORIES = {
    "Moves": {"table": "rpt_pokemon_moves_monthly", "name": "move_name", "rank": "move_rank", "singular": "Move", **SHARE},
    "Items": {"table": "rpt_pokemon_items_monthly", "name": "item_name", "rank": "item_rank", "singular": "Item", **SHARE, "image": "item_sprite_url"},
    "Abilities": {"table": "rpt_pokemon_abilities_monthly", "name": "ability_name", "rank": "ability_rank", "singular": "Ability", **SHARE},
    "Tera types": {"table": "rpt_pokemon_tera_types_monthly", "name": "tera_type", "rank": "tera_rank", "singular": "Tera type", **SHARE},
    "Natures": {"table": "rpt_pokemon_natures_monthly", "name": "nature_name", "rank": "nature_rank", "singular": "Nature", **SHARE},
    "Teammates": {
        "table": "rpt_pokemon_teammates_monthly", "name": "teammate_name", "rank": "teammate_rank", "singular": "Teammate",
        **SHARE, "image": "teammate_sprite_url",
    },
    "Checks and counters": {
        "table": "rpt_pokemon_checks_counters_monthly", "name": "counter_name", "rank": "counter_rank",
        "singular": "Counter", "value": "ko_or_switch_rate",
        "pick_column": "smogon_score", "pick": "sum(pick_value) / (select count(distinct month) from in_range)",
        "measure": "KO or switch rate", "fill_zero": False, "image": "counter_sprite_url",
    },
}

# Categorical palette, in fixed slot order (blue, orange, aqua, yellow, magenta, green,
# violet, red). Validated for colorblind separation between neighbours; 8 is the cap,
# which is why "top N" stops at 8.
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]

# Type badge colours (the games' usual palette).
TYPE_COLORS = {
    "normal": "#9fa19f", "fire": "#e62829", "water": "#2980ef", "grass": "#3fa129", "electric": "#fac000",
    "ice": "#3dcef3", "fighting": "#ff8000", "poison": "#9141cb", "ground": "#915121", "flying": "#81b9ef",
    "psychic": "#ef4179", "bug": "#91a119", "rock": "#afa981", "ghost": "#704170", "dragon": "#5060e1",
    "dark": "#624d4e", "steel": "#60a1b8", "fairy": "#ef70ef",
}

# A Pokémon below this usage rate appears on so few teams that its shares are noisy.
LOW_USAGE = 0.01


def pretty(name: str) -> str:
    """PokeAPI slugs to display names: 'extreme-speed' -> 'Extreme Speed'."""
    return " ".join(part.capitalize() for part in name.split("-"))


def showdown_id(name: str) -> str:
    """Same rule as the dbt to_showdown_id() macro: lowercase alphanumerics only."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def format_label(fmt: str) -> str:
    """'gen9ou' -> 'Gen 9 OU', 'gen9vgc2025regg' -> 'Gen 9 VGC 2025 Reg G',
    'gen9championsvgc2026regmc' -> 'Champions VGC 2026 Reg M-C' (Pokémon Champions)."""
    rest = fmt.removeprefix("gen9")
    game = "Gen 9"
    if rest.startswith("champions"):
        rest, game = rest.removeprefix("champions"), "Champions"
    vgc = re.fullmatch(r"vgc(\d{4})(?:reg(?:ulation)?([a-z]+)|series(\d))", rest)
    if vgc:
        year, reg, series = vgc.groups()
        return f"{game} VGC {year} " + (f"Reg {'-'.join(reg.upper())}" if reg else f"Series {series}")
    return f"{game} {rest.capitalize() if rest == 'ubers' else rest.upper()}"


# --- Data access ----------------------------------------------------------------------

@st.cache_resource
def connection() -> duckdb.DuckDBPyConnection:
    if DB_PATH.startswith("md:"):
        # Hosted: the tables live in MotherDuck (copied by publish_motherduck.py) and the
        # token comes from MOTHERDUCK_TOKEN in the environment (Streamlit secrets). Access
        # is limited by the token itself; DuckDB's read_only flag is for local files.
        return duckdb.connect(DB_PATH)
    # Local file, read-only: the app never writes, and DuckDB allows any number of
    # read-only connections, so the app doesn't block (or get blocked by) other readers.
    return duckdb.connect(DB_PATH, read_only=True)


def query(sql: str, params: list) -> pd.DataFrame:
    # A cursor per query: Streamlit serves each browser session on its own thread, and a
    # DuckDB connection object shouldn't be shared across threads, while cursors can.
    return connection().cursor().execute(sql, params).df()


@st.cache_data
def formats() -> pd.DataFrame:
    # The abilities table is the smallest rpt table and has a row for every Pokémon seen
    # (a Pokémon's weight is the sum of its ability weights), so it is the cheapest
    # place to read "what exists".
    return query(
        """
        select format, list(distinct cutoff order by cutoff) as cutoffs,
               count(distinct month) as months, max(month) as last_month
        from presentation.rpt_pokemon_abilities_monthly
        group by format
        order by last_month desc, months desc, format
        """,
        [],
    )


@st.cache_data
def pokemon_options(fmt: str, cutoff: int) -> pd.DataFrame:
    df = query(
        """
        select smogon_pokemon, any_value(pokemon_name) as pokemon_name,
               max(pokemon_usage_rate) as peak_usage, count(distinct month) as months
        from presentation.rpt_pokemon_abilities_monthly
        where format = ? and cutoff = ?
        group by smogon_pokemon
        order by peak_usage desc
        """,
        [fmt, cutoff],
    )
    # Labels: most Pokémon have a unique PokeAPI name, but all 17 Arceus types map to
    # 'arceus'. For those, take the form from the Showdown ID ('arceusfire' -> Fire).
    dupes = df["pokemon_name"].duplicated(keep=False)

    def label(row) -> str:
        base = pretty(row.pokemon_name)
        if dupes[row.Index]:
            form = row.smogon_pokemon.removeprefix(showdown_id(row.pokemon_name))
            return f"{base}-{form.capitalize()}" if form else base
        return base

    df["label"] = [label(r) for r in df.itertuples()]
    return df


@st.cache_data
def pokemon_info(mon: str) -> dict:
    """Display name, types, base stats and images for the header (one row of rpt_pokemon)."""
    df = query("select * from presentation.rpt_pokemon where smogon_pokemon = ?", [mon])
    return df.iloc[0].to_dict() if not df.empty else {}


@st.cache_data
def months_for(fmt: str, cutoff: int) -> list:
    df = query(
        """
        select distinct month from presentation.rpt_pokemon_abilities_monthly
        where format = ? and cutoff = ? order by month
        """,
        [fmt, cutoff],
    )
    return list(df["month"])


@st.cache_data
def pokemon_usage(fmt: str, cutoff: int, mon: str) -> pd.DataFrame:
    return query(
        """
        select distinct month, pokemon_usage_rate, pokemon_usage_rank
        from presentation.rpt_pokemon_abilities_monthly
        where format = ? and cutoff = ? and smogon_pokemon = ?
        order by month
        """,
        [fmt, cutoff, mon],
    )


@st.cache_data
def category_history(category: str, fmt: str, cutoff: int, mon: str, start, end, top_n: int) -> pd.DataFrame:
    """Every month of history, within the range, for the N things with the highest peak
    share that were in the top N in at least one month of it.

    Filtering to "top N in each month" would hide anything that was big for a while but
    never at the top in the latest month (Tera Blast on Dragonite in 2025), and would cut
    lines off whenever a thing dropped to rank N+1. So: pick the things first, then chart
    their whole history. Over a long range many things pass "ever top N", so keep the N
    with the highest peak (also keeps the chart within the 8-colour palette).
    """
    cfg = CATEGORIES[category]
    # Table and column names come from the CATEGORIES dict above, never from the user;
    # every user-chosen value goes in as a ? parameter.
    sql = f"""
        with in_range as (
            select month, {cfg['name']} as thing, {cfg['value']} as usage_share,
                   {cfg['pick_column']} as pick_value, {cfg['rank']} as thing_rank,
                   {cfg['image'] or 'null'} as image
            from presentation.{cfg['table']}
            where format = ? and cutoff = ? and smogon_pokemon = ?
              and month between ? and ?
        ),
        picked as (
            select thing, {cfg['pick']} as pick_score, any_value(image) as image
            from in_range
            group by thing
            having min(thing_rank) <= ?
            order by pick_score desc, thing
            limit ?
        ),
        -- Months where this category has data for this Pokémon. Inside those, a picked
        -- thing with no row was simply not used: 0, so its line drops instead of jumping
        -- across the gap. Outside them there is no data at all (the Pokémon wasn't in the
        -- format, or Smogon didn't publish the category yet: Tera types start 2024-08),
        -- which is "unknown", not 0, so those months get no rows.
        months as (select distinct month from in_range)
        select m.month, p.thing, coalesce(r.usage_share, 0) as usage_share, p.pick_score, p.image
        from months m
        cross join picked p
        {'left' if cfg['fill_zero'] else 'inner'} join in_range r on r.month = m.month and r.thing = p.thing
        order by m.month, p.pick_score desc
    """
    return query(sql, [fmt, cutoff, mon, start, end, top_n, top_n])


# --- Page -----------------------------------------------------------------------------

st.set_page_config(page_title="Dowsing Machine", page_icon=":material/insights:", layout="wide")
st.title("Dowsing Machine")
st.caption(
    "How competitive Pokémon sets change over time, from Smogon's monthly usage stats "
    "(Pokémon Showdown ladder, Gen 9)."
)

if not DB_PATH.startswith("md:") and not os.path.exists(DB_PATH):
    st.error(f"Database not found at `{DB_PATH}`. Run the loaders and `dbt build` first.")
    st.stop()

fmts = formats()

# The URL carries the current selection (?format=gen9ou&cutoff=1695&pokemon=dragonite&show=items),
# so any view can be shared or bookmarked as a link. Values from the URL are only used to
# pick among the dropdowns' own options, so a bad link falls back to the defaults.
url = st.query_params
SHOW_SLUGS = {name: name.split()[0].lower() for name in CATEGORIES}  # "Tera types" -> "tera"


def index_of(options, value, default: int) -> int:
    options = list(options)
    return options.index(value) if value in options else default


# Filters live in one row above the charts so the chart's context is always in view.
c1, c2, c3, c4 = st.columns([2, 1.2, 2.2, 1.2])

with c1:
    fmt = st.selectbox(
        "Format",
        fmts["format"],
        index=index_of(fmts["format"], url.get("format"), index_of(fmts["format"], "gen9ou", 0)),
        format_func=format_label,
    )

cutoffs = [int(c) for c in fmts.loc[fmts["format"] == fmt, "cutoffs"].iloc[0]]
with c2:
    # Default to the second-highest cutoff (1695 in OU, 1630 elsewhere): skilled players,
    # but still plenty of games. The top cutoff is a much smaller sample.
    cutoff = st.selectbox(
        "Rating cutoff",
        cutoffs,
        index=index_of(cutoffs, int(url["cutoff"]) if url.get("cutoff", "").isdigit() else None, max(len(cutoffs) - 2, 0)),
        help=(
            "Smogon weights each team by its player's rating. 0 counts every game equally "
            f"(all players); {cutoffs[-1]} counts only the top of the ladder. Higher cutoffs "
            "show what strong players use, from fewer games."
        ),
    )

mons = pokemon_options(fmt, cutoff)
with c3:
    default_mon = "dragonite" if "dragonite" in set(mons["smogon_pokemon"]) else mons["smogon_pokemon"].iloc[0]
    mon = st.selectbox(
        "Pokémon",
        mons["smogon_pokemon"],
        index=index_of(mons["smogon_pokemon"], url.get("pokemon"), index_of(mons["smogon_pokemon"], default_mon, 0)),
        format_func=dict(zip(mons["smogon_pokemon"], mons["label"])).get,
        help="Sorted by peak usage in this format. Type to search.",
    )
mon_label = mons.loc[mons["smogon_pokemon"] == mon, "label"].iloc[0]

with c4:
    category = st.selectbox(
        "Show", list(CATEGORIES), index=index_of(SHOW_SLUGS.values(), url.get("show"), 0)
    )

months = months_for(fmt, cutoff)
c5, c6 = st.columns([3, 1])
with c5:
    if len(months) > 1:
        start, end = st.select_slider(
            "Months",
            options=months,
            value=(months[0], months[-1]),
            format_func=lambda m: m.strftime("%b %Y"),
        )
    else:
        start = end = months[0]
with c6:
    top_n = st.slider(
        "Top N",
        1,
        len(PALETTE),
        int(url["top"]) if url.get("top", "").isdigit() and 1 <= int(url["top"]) <= len(PALETTE) else len(PALETTE),
        help=(
            "Shows the N with the highest peak share in the range, so something big for only a few months "
            "still shows up. Checks and counters: the N with the best average score over the range."
        ),
    )

# --- Pokémon usage --------------------------------------------------------------------

usage = pokemon_usage(fmt, cutoff, mon)
usage_in_range = usage[(usage["month"] >= start) & (usage["month"] <= end)]

if usage_in_range.empty:
    st.info(f"{mon_label} has no {format_label(fmt)} data between {start:%b %Y} and {end:%b %Y}.")
    st.stop()

latest = usage_in_range.iloc[-1]
info = pokemon_info(mon)


def type_badges(info: dict) -> str:
    types = [t for t in (info.get("type_1"), info.get("type_2")) if isinstance(t, str)]
    return " ".join(
        f'<span style="background:{TYPE_COLORS.get(t, "#888")};color:#fff;padding:2px 10px;'
        f'border-radius:10px;font-size:0.85rem;font-weight:600">{t.capitalize()}</span>'
        for t in types
    )


# Header: artwork, name and types on the left, this Pokémon's usage on the right.
art, m1, m2, m3 = st.columns([1.1, 1, 1, 1], vertical_alignment="center")
with art:
    if info.get("artwork_url"):
        st.image(info["artwork_url"], width=110)
    st.markdown(f"**{mon_label}**<br>{type_badges(info)}", unsafe_allow_html=True)
m1.metric(f"Usage, {latest['month']:%b %Y}", f"{latest['pokemon_usage_rate']:.1%}")
m2.metric("Usage rank", f"#{int(latest['pokemon_usage_rank'])}")
m3.metric("Months with data", f"{len(usage_in_range)} of {sum(start <= m <= end for m in months)}")

if usage_in_range["pokemon_usage_rate"].median() < LOW_USAGE:
    st.warning(
        f"{mon_label} is rare in {format_label(fmt)} (usually under {LOW_USAGE:.0%} of teams), "
        "so the shares below come from few teams and jump around. Try a lower cutoff or "
        "another format."
    )

# --- Category chart -------------------------------------------------------------------

hist = category_history(category, fmt, cutoff, mon, start, end, top_n)
if hist.empty:
    if category == "Tera types" and fmt.startswith("gen9champions"):
        st.info("Pokémon Champions has no Terastallization, so there are no Tera types to show.")
    else:
        st.info(f"No {category.lower()} data for {mon_label} in this range.")
    st.stop()

hist["label"] = hist["thing"].map(pretty)

# Colour follows the thing, never its rank: slots go out by peak share in the range (peak
# score for counters), so a thing keeps its colour from month to month.
order = hist.groupby("label")["pick_score"].max().sort_values(ascending=False).index.tolist()

st.subheader(f"{mon_label}: {category.lower()} in {format_label(fmt)}, cutoff {cutoff}")
CATEGORY_NOTES = {
    "Moves": "Share of this Pokémon's teams running each move. A set has up to 4 moves, so shares add up to about 400%.",
    "Items": "Share of this Pokémon's teams holding each item.",
    "Abilities": "Share of this Pokémon's teams running each ability.",
    "Tera types": "Share of this Pokémon's teams with each Tera type. Smogon's stats include Tera types from Aug 2024 on.",
    "Natures": "Share of this Pokémon's teams with each nature (Smogon reports full EV spreads; these are summed by nature).",
    "Teammates": "Share of this Pokémon's teams that include each teammate. A team has five partners, so shares add up to about 500%.",
    "Checks and counters": (
        "How often each counter KO'd this Pokémon or forced it to switch out when they met. Ranked like Smogon "
        "does, by that rate minus 4 standard deviations, so counters with many matchups beat lucky small samples. "
        "Smogon only lists pairs with at least 20 matchups; months below that are left out of a line."
    ),
}
st.caption(CATEGORY_NOTES[category])
first_month = hist["month"].min()
if first_month > usage_in_range["month"].min():
    st.caption(f"No {category.lower()} data for {mon_label} before {first_month:%b %Y}.")

X_MONTH = alt.X("month:T", title=None, axis=alt.Axis(format="%b %Y", grid=False, labelOverlap=True))


def color(legend=None) -> alt.Color:
    return alt.Color("label:N", title=None, scale=alt.Scale(domain=order, range=PALETTE[: len(order)]), legend=legend)


def small_multiples(hist: pd.DataFrame) -> alt.FacetChart:
    """One small chart per thing: its own line in colour, every other line in faint grey
    behind it for context. Nobody has to match colours to a legend, and lines that sit on
    top of each other (Earthquake vs Dragon Dance) stay readable. All panels share one
    y-axis, so heights compare across panels."""
    # Each panel needs every line (the grey ones too), so copy the data once per panel
    # and flag which line is the panel's own. Tiny: at most 8 x 8 x 49 rows.
    panels = pd.concat([hist.assign(panel=p) for p in order], ignore_index=True)
    panels["own"] = panels["label"] == panels["panel"]
    # One row per panel carries its sprite/icon (drawn once, not once per month).
    panels["icon"] = panels["own"] & ~panels.duplicated(["panel", "own"])
    columns = min(len(order), 4)
    width = int(1000 / columns) - 30

    hover = alt.selection_point(fields=["month"], nearest=True, on="pointerover", empty=False)
    base = alt.Chart().encode(
        x=X_MONTH, y=alt.Y("usage_share:Q", title=None, axis=alt.Axis(format="%", tickCount=4))
    )
    context = base.transform_filter("!datum.own").mark_line(strokeWidth=1, color="#d9d9d9").encode(detail="label:N")
    own = base.transform_filter("datum.own").mark_line(strokeWidth=2.5).encode(color=color())
    # Hovering any panel marks the same month in all of them, with the value in a tooltip.
    dots = (
        base.transform_filter("datum.own")
        .mark_point(filled=True, size=55)
        .encode(
            color=color(),
            opacity=alt.condition(hover, alt.value(1), alt.value(0)),
            tooltip=[
                alt.Tooltip("label:N", title=CATEGORIES[category]["singular"]),
                alt.Tooltip("month:T", title="Month", format="%b %Y"),
                alt.Tooltip("usage_share:Q", title=CATEGORIES[category]["measure"], format=".1%"),
            ],
        )
        .add_params(hover)
    )
    layers = [context, own, dots]
    if hist["image"].notna().any():
        # Sprite at the right end of the panel's title row (above the plot, clear of the lines).
        layers.append(
            base.transform_filter("datum.icon").mark_image(width=40, height=40)
            .encode(url="image:N", x=alt.value(width - 20), y=alt.value(-22))
        )
    return (
        alt.layer(*layers, data=panels)
        .properties(width=width, height=150)
        .facet(
            facet=alt.Facet(
                "panel:N", sort=order, title=None,
                header=alt.Header(labelFontSize=14, labelFontWeight="bold", labelAnchor="start", labelPadding=4),
            ),
            columns=columns,
            spacing={"row": 34, "column": 16},
        )
    )


def combined(hist: pd.DataFrame) -> alt.LayerChart:
    """All lines on one chart. Clicking a legend entry fades the others."""
    pick = alt.selection_point(fields=["label"], bind="legend")
    hover = alt.selection_point(fields=["month"], nearest=True, on="pointerover", empty=False)
    base = alt.Chart(hist).encode(
        x=X_MONTH,
        y=alt.Y("usage_share:Q", title=CATEGORIES[category]["measure"], axis=alt.Axis(format="%")),
        color=color(alt.Legend(orient="top", labelLimit=200)),
    )
    lines = base.mark_line(strokeWidth=2.5).encode(
        opacity=alt.condition(pick, alt.value(1), alt.value(0.12))
    ).add_params(pick)
    points = base.mark_point(filled=True, size=60).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0))
    )
    # An invisible rule per month catches the pointer; the visible crosshair follows it.
    rule = (
        alt.Chart(hist)
        .transform_pivot("label", value="usage_share", groupby=["month"])
        .mark_rule(color="#999999")
        .encode(
            x="month:T",
            opacity=alt.condition(hover, alt.value(0.6), alt.value(0)),
            tooltip=[alt.Tooltip("month:T", title="Month", format="%b %Y")]
            + [alt.Tooltip(f"{label}:Q", title=label, format=".1%") for label in order],
        )
        .add_params(hover)
    )
    return (lines + points + rule).properties(height=420)


view = st.segmented_control(
    "View",
    ["Separate", "Combined"],
    default="Combined" if url.get("view") == "combined" else "Separate",
    label_visibility="collapsed",
)
st.query_params.update(
    format=fmt, cutoff=str(cutoff), pokemon=mon, show=SHOW_SLUGS[category], top=str(top_n),
    **({"view": "combined"} if view == "Combined" else {}),
)
if view != "Combined" and "view" in st.query_params:
    del st.query_params["view"]
if view == "Combined":
    st.caption("Click a legend entry to highlight it; shift-click to add more, double-click to reset.")
    st.altair_chart(combined(hist), width="stretch")
else:
    st.altair_chart(small_multiples(hist))

# A table view of the same numbers: exact values, and readable without colour.
# One row per thing (same order as the charts), months newest first.
with st.expander("Table"):
    # In percent (x100) so every cell gets the same one-decimal format.
    table = hist.pivot(index="label", columns="month", values="usage_share").loc[order] * 100
    table = table[sorted(table.columns, reverse=True)]
    table.columns = [m.strftime("%Y-%m") for m in table.columns]
    images = hist.groupby("label")["image"].first()
    if images.notna().any():
        table.insert(0, "image", images.loc[order])
    singular = CATEGORIES[category]["singular"]
    st.dataframe(
        table.rename_axis(singular),
        width="stretch",
        column_config={
            "image": st.column_config.ImageColumn("", width="small"),
            **{c: st.column_config.NumberColumn(c, format="%.1f%%") for c in table.columns if c != "image"},
        },
    )

# --- Pokémon usage chart --------------------------------------------------------------

st.subheader(f"{mon_label} usage in {format_label(fmt)}")
st.caption("Share of all teams with this Pokémon. Big jumps usually mean a tier or ban change, not a trend.")
usage_chart = (
    alt.Chart(usage_in_range)
    .mark_line(strokeWidth=2, color=PALETTE[0], point=alt.OverlayMarkDef(size=40, color=PALETTE[0]))
    .encode(
        x=alt.X("month:T", title=None, axis=alt.Axis(format="%b %Y", grid=False)),
        y=alt.Y("pokemon_usage_rate:Q", title="Usage", axis=alt.Axis(format="%")),
        tooltip=[
            alt.Tooltip("month:T", title="Month", format="%b %Y"),
            alt.Tooltip("pokemon_usage_rate:Q", title="Usage", format=".1%"),
            alt.Tooltip("pokemon_usage_rank:Q", title="Rank"),
        ],
    )
    .properties(height=220)
)
st.altair_chart(usage_chart, width="stretch")
