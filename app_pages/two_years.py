"""Zoomed out: two years. Cumulative cancellations, real vs simulation."""

import altair as alt
import pandas as pd
import streamlit as st

from app_common import (
    HANDLER_SHORT, SERIES, SERIES_COLORS, color_scale, describe, load_data, run_scenario, run_today, scenario,
    warn_long_haul,
)
import deicing_sim as ds

flights, days = load_data()
sc = scenario()

st.title("Zoom out: two years")
st.caption(describe(sc))

scope = st.segmented_control(
    "Days to simulate",
    ["20 days with cancellations", "All 230 days with de-icing"],
    default="20 days with cancellations", required=True,
    help="On the other days nobody was cancelled and the model agrees. Simulating all days takes about a minute the first time.",
)
dates = days.index[(days["cancelled"] > 0) if scope.startswith("20") else (days["need"] > 0)]

rows = []
progress = st.progress(0.0, text="Simulating…")
for i, date in enumerate(dates):
    for handler in ds.HANDLERS:
        today, _ = run_today(date, handler, sc["max_wait"])
        mine, n = run_scenario(date, handler, sc)
        rows.append({
            "date": date, "handler": handler, "day type": days.loc[date, "day_type"], "trucks": n,
            "Actual": int(days.loc[date, f"cancelled_{HANDLER_SHORT[handler]}"]),
            "Simulated today": int(today["cancelled"].sum()),
            "Your scenario": int(mine["cancelled"].sum()),
            "late today": ds.long_haul_late(today, sc["max_wait"]), "late mine": ds.long_haul_late(mine, sc["max_wait"]),
        })
    progress.progress((i + 1) / len(dates), text=f"Simulating {date:%d %b %Y}…")
progress.empty()
res = pd.DataFrame(rows)

totals = res[SERIES].sum()
with st.container(horizontal=True):
    st.metric("Actual cancellations", f"{totals['Actual']:,}", border=True)
    st.metric("Simulated today", f"{totals['Simulated today']:,}",
              f"{totals['Simulated today'] - totals['Actual']:+,} vs actual", delta_color="off", border=True)
    st.metric("Your scenario", f"{totals['Your scenario']:,}",
              f"{totals['Your scenario'] - totals['Simulated today']:+,} vs today", delta_color="inverse", border=True)
    change = totals["Your scenario"] / totals["Simulated today"] - 1 if totals["Simulated today"] else 0
    st.metric("Change vs today", f"{change:+.0%}", border=True)

warn_long_haul(int(res["late today"].sum()), int(res["late mine"].sum()), sc["max_wait"])

daily = res.groupby("date")[SERIES].sum().reindex(days.index, fill_value=0).cumsum()
cum = daily.reset_index().melt(id_vars="DATE", var_name="series", value_name="cumulative cancellations")
extreme = pd.DataFrame({"date": days.index[days["day_type"] == "extreme"]})

with st.container(border=True):
    st.markdown("**Cumulative cancellations, Dec 2021 – Dec 2023** (grey: extreme days)")
    bands = alt.Chart(extreme).mark_rule(color="#e6e6e6", strokeWidth=6).encode(x="date:T")
    lines = (
        alt.Chart(cum).mark_line(interpolate="step-after", strokeWidth=2)
        .encode(
            x=alt.X("DATE:T", title=None, axis=alt.Axis(format="%b %Y")),
            y=alt.Y("cumulative cancellations:Q", title="cumulative cancellations"),
            color=alt.Color("series:N", scale=color_scale(), legend=alt.Legend(orient="top", title=None)),
            tooltip=[alt.Tooltip("DATE:T", format="%d %b %Y"), "series:N", "cumulative cancellations:Q"],
        )
    )
    st.altair_chart((bands + lines).properties(height=360))

left, right = st.columns([2, 3])
with left.container(border=True):
    st.markdown("**By day type and handler**")
    by_type = res.groupby(["day type", "handler"])[SERIES].sum().reset_index()
    st.dataframe(by_type, hide_index=True)
with right.container(border=True):
    st.markdown("**Bad days, cancellations per handler**")
    bad = res[res["Actual"] + res["Simulated today"] + res["Your scenario"] > 0].copy()
    bad["date"] = bad["date"].dt.strftime("%Y-%m-%d")
    st.dataframe(
        bad[["date", "day type", "handler", "trucks"] + SERIES],
        hide_index=True, height=300,
        column_config={"trucks": st.column_config.NumberColumn("trucks in scenario")},
    )
