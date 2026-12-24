"""All queue orders side by side: simulation on the bad days, and what we conclude from it."""

import altair as alt
import pandas as pd
import streamlit as st

from app_common import (
    CALIBRATED_CHANGEOVER, CURRENT_PRACTICE, describe, load_data, observed_trucks, requests_for, run_scenario, scenario,
    trucks_for,
)
import deicing_sim as ds

KEEP, DROP = "Long-haul goes first", "No long-haul priority"
# name -> (long-haul priority?, how it orders the waiting flights)
ORDERS = {
    "FCFS": (DROP, "First come, first served, by scheduled departure."),
    "Long-haul first (current practice)": (KEEP, "Long-haul and wide-bodies, then first come, first served."),
    "Shortest job first": (KEEP, "Then the smallest job (duration × trucks)."),
    "Newest first": (KEEP, "Then the flight that became ready last."),
    "Longest job first": (KEEP, "Then the largest job."),
    "Earliest deadline first": (KEEP, "Then the flight closest to cancellation. Every flight has the same maximum wait, so this is almost current practice."),
    "Highest response ratio": (KEEP, "Then the longest wait relative to the job's duration."),
    "Shortest job, urgent first": (KEEP, f"Then flights with at most {ds.URGENT_MIN} min left before cancellation, then the smallest job."),
    "FCFS / shortest job blend": (KEEP, "Then a weighted mix of job size and arrival time. The weight was chosen on these same days, so it is slightly flattered."),
    "Moore-Hodgson": (KEEP, "Then by deadline, but when not everyone can make it the largest jobs move to the back. Replanned at every event."),
    "Shortest job, no long-haul priority": (DROP, "The smallest job first, whatever the flight."),
    "Long-haul last, then FCFS": (DROP, "All short-haul by scheduled departure, then long-haul."),
    "Long-haul last, then shortest job": (DROP, "All short-haul by job size, then long-haul."),
}
CXL, LATE = "Short-haul cancelled", "Long-haul waiting too long"
RANDOM_SEEDS = 10  # the random baseline is the average of this many random orders

flights, days = load_data()
sc = scenario()
max_wait = sc["max_wait"]
today_settings = {**sc, "trucks_mode": "As actually running", "changeover": CALIBRATED_CHANGEOVER[max_wait]}


bad = days.index[days["cancelled"] > 0]


def outcome(sims, max_wait):
    """Key figures of one queue order over all simulated days."""
    long_haul = sims["long_haul"]
    missed = sims["cancelled"] | (long_haul & (sims["wait"] > max_wait))
    return {
        CXL: int(sims["cancelled"].sum()), LATE: ds.long_haul_late(sims, max_wait), "Total": int(missed.sum()),
        "Seats": int(sims.loc[missed, "seats"].sum()),
        "Wait short-haul": sims.loc[~long_haul, "wait"].mean(), "Wait long-haul": sims.loc[long_haul, "wait"].mean(),
    }


@st.cache_data(max_entries=50, show_spinner="Simulating the random baseline…")
def random_baseline(settings):
    """Long-haul first, then random: the average outcome over RANDOM_SEEDS random orders."""
    inputs = [
        (requests_for(d, h), observed_trucks(d, h) if trucks_for(settings, h) == "observed" else trucks_for(settings, h))
        for d in bad for h in ds.HANDLERS
    ]
    policies = [ds.random_order(flights.index, seed) for seed in range(RANDOM_SEEDS)]
    return pd.DataFrame([
        outcome(pd.concat([
            ds.simulate(req, max(n, 1), policy, settings["max_wait"], settings["changeover"]) for req, n in inputs
        ]), settings["max_wait"])
        for policy in policies
    ]).mean()


def compare_orders(settings):
    """Every queue order on every bad day, for both handlers together: one row per order."""
    progress = st.progress(0.0, text="Simulating…")
    rows = []
    for k, name in enumerate(ds.POLICIES):
        progress.progress(k / len(ds.POLICIES), text=f"Simulating {name}…")
        sims = pd.concat([run_scenario(d, h, {**settings, "policy": name})[0] for d in bad for h in ds.HANDLERS])
        rows.append({"Queue order": name, "Group": ORDERS[name][0], **outcome(sims, max_wait)})
    progress.empty()
    return pd.DataFrame(rows).sort_values("Total", ignore_index=True)


st.title("Queue orders compared")
st.markdown(
    f"All {len(ds.POLICIES)} queue orders on the 20 days with cancellations, both handlers together. "
    "Only the order in which waiting flights are served differs."
)
choice = st.segmented_control(
    "Trucks and changeover", ["Today", "Your scenario"], default="Today", required=True, key="orders_settings",
    help="'Today': trucks as actually running and the calibrated changeover. 'Your scenario': the sidebar settings.",
)
settings = today_settings if choice == "Today" else sc
st.caption(describe({**settings, "policy": "every queue order"}))

res = compare_orders(settings)
rnd = random_baseline(settings)

with st.container(border=True):
    st.markdown(f"**Flights not de-iced within {max_wait} min** (fewer is better)")
    long = res.melt(["Queue order", "Group", "Total"], [CXL, LATE], "Outcome", "Flights")
    long["stack"] = long["Outcome"].map({CXL: 0, LATE: 1})
    y = alt.Y("Queue order:N", sort=list(res["Queue order"]), title=None, axis=alt.Axis(labelLimit=260, ticks=False, domain=False))
    bars = alt.Chart(long).mark_bar(size=16, stroke="white", strokeWidth=2).encode(
        x=alt.X("Flights:Q", title=None, axis=None, scale=alt.Scale(domainMax=int(max(res["Total"].max(), rnd["Total"]) * 1.08), nice=False)), y=y, order="stack:Q",
        color=alt.Color("Outcome:N", legend=alt.Legend(orient="top", title=None),
                        scale=alt.Scale(domain=[CXL, LATE], range=["#7a4fd0", "#c98500"])),
        tooltip=["Queue order:N", "Group:N", "Outcome:N", "Flights:Q", "Total:Q"],
    )
    label = alt.Chart(res).encode(x="Total:Q", y=y, text=alt.Text("Total:Q", format=","))
    background = "#0e1117" if st.context.theme.type == "dark" else "white"
    halo = label.mark_text(align="left", dx=5, color=background, stroke=background, strokeWidth=4)  # hides the line behind a label
    labels = halo + label.mark_text(align="left", dx=5, color="#999999" if background != "white" else "#666666")
    baseline = alt.Chart(pd.DataFrame({"Total": [rnd["Total"]]})).mark_rule(color="#666666", strokeDash=[5, 4], strokeWidth=1.5).encode(
        x="Total:Q", tooltip=[alt.Tooltip("Total:Q", title="Random order", format=",.0f")])
    st.altair_chart((bars + baseline + labels).properties(height=400))
    st.caption(
        f"Dashed line: a random order with long-haul first ({rnd['Total']:,.0f}, average of {RANDOM_SEEDS} random orders). "
        f"The model never cancels long-haul flights, however long they wait. An order that leaves them waiting would "
        f"look too good, so long-haul flights waiting more than {max_wait} min are counted too."
    )

st.dataframe(
    res[["Queue order", CXL, LATE, "Total", "Seats", "Wait short-haul", "Wait long-haul"]], hide_index=True, height="content",
    column_config={"Seats": st.column_config.NumberColumn(format="localized", help="Average seats on the flights in Total")} | {c: st.column_config.NumberColumn(f"{c} (min)", format="%.0f", help="Average wait of de-iced flights")
                   for c in ["Wait short-haul", "Wait long-haul"]},
)
with st.expander("How each queue order works"):
    st.table(pd.DataFrame([(n, *v) for n, v in ORDERS.items()], columns=["Queue order", "Group", "How it works"]).set_index("Queue order"))

# --------------------------------------------------------- conclusions
# Always about today's trucks and changeover, with the numbers taken from the simulation.

base = res if choice == "Today" else compare_orders(today_settings)
rnd_today = random_baseline(today_settings)
t = base.set_index("Queue order")
now = t.loc[CURRENT_PRACTICE]
keep = t[t["Group"] == KEEP]
best = keep.loc[keep["Total"].idxmin()]
worse = keep.index[keep["Total"] > rnd_today["Total"]]
worse_text = (
    f" Worse than random: {' and '.join(f'*{name}*' for name in worse)}." if len(worse) else ""
)
last = t.loc["Long-haul last, then FCFS"]
sjf, urgent, fcfs = t.loc["Shortest job first"], t.loc["Shortest job, urgent first"], t.loc["FCFS"]

st.subheader("Conclusions")
st.caption(f"With today's trucks and changeover, cancelling after {max_wait} min.")
with st.container(border=True):
    st.markdown(f"""
1. **If long-haul keeps going first, a smarter order barely helps.** The best of these {len(keep)} orders,
   *{best.name}*, brings the total from {now['Total']:,} to {best['Total']:,} ({best['Total'] / now['Total'] - 1:+.0%}).
   Every truck is busy, so the order mostly decides *which* flights are cancelled.
2. **Moving long-haul to the back does change the number.** *Long-haul last, then FCFS* cancels {last[CXL]:,} short-haul
   flights instead of {now[CXL]:,}. Counting long-haul flights that wait too long as well, the total goes from
   {now['Total']:,} to {last['Total']:,} ({last['Total'] / now['Total'] - 1:+.0%}). A long-haul flight takes about
   2.5 times the truck time of a short-haul flight.
3. **That gain has a price, and is smaller in seats.** Long-haul aircraft have about twice as many seats, so the seats on
   those flights only go from {now['Seats']:,} to {last['Seats']:,} ({last['Seats'] / now['Seats'] - 1:+.0%}). {last[LATE]} of the 693 long-haul flights then wait more than {max_wait} min, and the average
   long-haul wait goes from {now['Wait long-haul'] / 60:.1f} to {last['Wait long-haul'] / 60:.1f} hours. In practice many of
   those would be cancelled too. This shows what the priority costs; it is not a plan to adopt as it is.
4. **Dropping the priority is not enough by itself.** Plain FCFS totals {fcfs['Total']:,}, more than today: long-haul flights
   wait longer, but still take their truck time in between.
5. **Realistic improvement: *Shortest job, urgent first*.** Total {urgent['Total']:,} against {now['Total']:,} today, and the
   average short-haul wait goes from {now['Wait short-haul']:.0f} to {urgent['Wait short-haul']:.0f} min. *Shortest job first*
   without the urgency rule waits even less ({sjf['Wait short-haul']:.0f} min), but its total is {sjf['Total']:,}.
6. **Today's order already beats a random one.** Serving long-haul first and the rest in random order gives a total of
   {rnd_today['Total']:,.0f} (average of {RANDOM_SEEDS} random orders), against {now['Total']:,} today and {best['Total']:,} for *{best.name}*.
   So today's order already brings {(rnd_today['Total'] - now['Total']) / (rnd_today['Total'] - best['Total']):.0%} of the gain from random to the best order.{worse_text}
""")
st.markdown("""
**Keep in mind**

- Seats are the average seats per flight in the data, not actual passengers. The cost of a cancellation is not in the
  data, and is probably higher for a long-haul flight.
- Waiting times only count flights that were de-iced. A short average wait can go together with more cancellations:
  the random order is an example.
- Orders based on job size assume the de-icing duration is known in advance. A planner would have to estimate it.
""")
