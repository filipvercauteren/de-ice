"""Zoomed in: one day, one handler. Real vs simulation."""

import altair as alt
import pandas as pd
import streamlit as st

from app_common import (
    busy_profile_sim, describe, line_chart, load_data, run_scenario, run_today, scenario, warn_long_haul,
)
import deicing_sim as ds

flights, days = load_data()
sc = scenario()

st.title("Zoom in: one day")
st.caption(describe(sc))

deicing_days = days[days["need"] > 0]
labels = {
    d: f"{d:%a %d %b %Y} · {r.need} need de-icing · {r.cancelled} cancelled" + (f" ({r.day_type})" if r.cancelled else "")
    for d, r in deicing_days.iterrows()
}
with st.container(horizontal=True, vertical_alignment="bottom"):
    only_bad = st.toggle("Only days with cancellations", value=True)
    options = [d for d in labels if not only_bad or days.loc[d, "cancelled"] > 0]
    default = pd.Timestamp("2022-12-14")
    date = st.selectbox("Day", options, index=options.index(default) if default in options else 0,
                        format_func=labels.get, width=520)
    handler = st.segmented_control("Handler", list(ds.HANDLERS), default="AviaPartner", required=True)

day = days.loc[date]
req_actual = ds.build_requests(flights, date, handler)
today, n_today = run_today(date, handler, sc["max_wait"])
mine, n_mine = run_scenario(date, handler, sc)

actual_cxl = int(req_actual["actual_cancelled"].sum())
today_cxl = int(today["cancelled"].sum())
mine_cxl = int(mine["cancelled"].sum())

with st.container(horizontal=True):
    st.metric("Needed de-icing", len(req_actual), border=True,
              help=f"{day['Temperature']:.1f} °C that day")
    st.metric("Actual cancellations", actual_cxl, border=True)
    st.metric("Simulated today", today_cxl, f"{today_cxl - actual_cxl:+d} vs actual", delta_color="off",
              border=True, help=f"{n_today} trucks running, as observed")
    st.metric("Your scenario", mine_cxl, f"{mine_cxl - today_cxl:+d} vs today", delta_color="inverse",
              border=True, help=f"{n_mine} trucks")
    served = mine[~mine["cancelled"]]
    st.metric("Avg wait de-iced flights", f"{served['wait'].mean():.0f} min" if len(served) else "–",
              f"{served['wait'].mean() - today.loc[~today['cancelled'], 'wait'].mean():+.0f} min vs today" if len(served) else None,
              delta_color="inverse", border=True)

warn_long_haul(ds.long_haul_late(today, sc["max_wait"]), ds.long_haul_late(mine, sc["max_wait"]), sc["max_wait"])

midnight = pd.Timestamp(date)
to_time = lambda minutes: midnight + pd.to_timedelta(minutes, unit="m")


def cumulative(times, name):
    times = sorted(times)
    return pd.DataFrame({"time": [to_time(5 * 60)] + [to_time(t) for t in times] + [to_time(27 * 60)],
                         "cancellations": [0] + list(range(1, len(times) + 1)) + [len(times)],
                         "series": name})


cum = pd.concat([
    cumulative(req_actual.loc[req_actual["actual_cancelled"], "ready"] + sc["max_wait"], "Actual"),
    cumulative(today["cancel_time"].dropna(), "Simulated today"),
    cumulative(mine["cancel_time"].dropna(), "Your scenario"),
])

observed = ds.busy_profile(flights, date, handler, start="05:00", hours=22)
busy = pd.concat([
    pd.DataFrame({"time": observed.index, "trucks busy": observed.values, "series": "Actual"}),
    pd.DataFrame({"time": (p := busy_profile_sim(mine, date)).index, "trucks busy": p.values, "series": "Your scenario"}),
])

left, right = st.columns(2)
with left.container(border=True):
    st.markdown("**Cumulative cancellations over the day**")
    st.altair_chart(line_chart(cum, "time:T", "cancellations:Q", "series:N", None, "cancellations"))
    st.caption("Real cancellations have no timestamp: they are placed at scheduled time + max wait, as in the model.")
with right.container(border=True):
    st.markdown("**Trucks busy de-icing**")
    rule = alt.Chart(pd.DataFrame({"y": [n_mine]})).mark_rule(strokeDash=[4, 4], color="#666666").encode(y="y:Q")
    st.altair_chart(
        line_chart(busy, "time:T", "trucks busy:Q", "series:N", None, "trucks busy",
                   domain=["Actual", "Your scenario"], colors=["#257de0", "#00b894"]) + rule
    )
    st.caption(f"Dashed line: {n_mine} trucks in your scenario. A wide-body counts as 2 trucks.")

with st.expander(f"Flights cancelled in your scenario ({mine_cxl})"):
    table = mine[mine["cancelled"]].assign(
        scheduled=lambda d: d["ready"].map(lambda m: to_time(m).strftime("%H:%M")),
        cancelled_at=lambda d: d["cancel_time"].map(lambda m: to_time(m).strftime("%H:%M")),
        **{"also cancelled in reality": lambda d: d["actual_cancelled"]},
    )[["scheduled", "cancelled_at", "subtype", "wide_body", "long_haul", "also cancelled in reality"]]
    st.dataframe(table, hide_index=True)
