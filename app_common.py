"""Shared helpers for the Streamlit app: cached data, cached simulations, scenario settings, charts."""

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

import deicing_sim as ds

CURRENT_PRACTICE = "Long-haul first (current practice)"
RANDOM_ORDER = "Random, long-haul first (baseline)"
QUEUE_ORDERS = [*ds.POLICIES, RANDOM_ORDER]  # the choices in the sidebar
# Changeover time (min) that makes "today" reproduce the real cancellations, per max wait
CALIBRATED_CHANGEOVER = {120: 3, 180: 6, 240: 9}

SERIES = ["Actual", "Simulated today", "Your scenario"]
SERIES_COLORS = ["#257de0", "#f47230", "#00b894"]
HANDLER_SHORT = {"AviaPartner": "AP", "SwissPort": "SP"}


# ------------------------------------------------------------------ data


@st.cache_resource(show_spinner="Loading two years of flight data…")
def load_data():
    """Flights and daily summary. Read-only and shared by all sessions."""
    flights = ds.load_flights()
    days = ds.daily_summary(flights, ds.load_weather())
    return flights, days


@st.cache_data(max_entries=1000, show_spinner=False)
def observed_trucks(date, handler):
    flights, _ = load_data()
    return ds.observed_trucks(flights, pd.Timestamp(date), handler)


@st.cache_data(max_entries=1000, show_spinner=False)
def requests_for(date, handler):
    flights, _ = load_data()
    return ds.build_requests(flights, pd.Timestamp(date), handler)


@st.cache_resource
def policy_for(name):
    """The policy behind a sidebar choice. Random is one fixed random order, so results are repeatable."""
    return ds.random_order(load_data()[0].index, seed=0) if name == RANDOM_ORDER else ds.POLICIES[name]


@st.cache_data(max_entries=5000, show_spinner=False)
def simulate_day(date, handler, trucks, policy, max_wait, changeover):
    """One simulated day for one handler. `trucks` is an int or "observed"."""
    n = observed_trucks(date, handler) if trucks == "observed" else int(trucks)
    sim = ds.simulate(requests_for(date, handler), max(n, 1), policy_for(policy), max_wait, changeover)
    return sim, n


# -------------------------------------------------------------- scenario


def scenario():
    """The scenario chosen in the sidebar, as a plain dict."""
    s = st.session_state
    return {
        "trucks_mode": s["trucks_mode"],
        "trucks": {"AviaPartner": s["trucks_AP"], "SwissPort": s["trucks_SP"]},
        "changeover": s["changeover"],
        "max_wait": s["max_wait"],
        "policy": s["policy"],
    }


def trucks_for(sc, handler):
    return "observed" if sc["trucks_mode"] == "As actually running" else sc["trucks"][handler]


def run_today(date, handler, max_wait):
    """The calibrated model of today's practice."""
    return simulate_day(date, handler, "observed", CURRENT_PRACTICE, max_wait, CALIBRATED_CHANGEOVER[max_wait])


def run_scenario(date, handler, sc):
    return simulate_day(date, handler, trucks_for(sc, handler), sc["policy"], sc["max_wait"], sc["changeover"])


def warn_long_haul(late_today, late_mine, max_wait):
    """Say so when a scenario saves cancellations by leaving long-haul flights waiting."""
    if late_mine > late_today:
        st.warning(
            f"In your scenario {late_mine} long-haul flights wait more than {max_wait} min, against {late_today} in "
            "*Simulated today*. The model never cancels them, so they are not in the cancellations above.",
            icon=":material/schedule:",
        )


def describe(sc):
    trucks = (
        "trucks as actually running"
        if sc["trucks_mode"] == "As actually running"
        else f"AP {sc['trucks']['AviaPartner']} / SP {sc['trucks']['SwissPort']} trucks"
    )
    return f"{trucks} · changeover {sc['changeover']} min · cancel after {sc['max_wait']} min · {sc['policy']}"


# ---------------------------------------------------------------- charts


def color_scale(domain=SERIES, colors=SERIES_COLORS):
    return alt.Scale(domain=domain, range=colors)


def line_chart(df, x, y, color, x_title, y_title, height=320, x_format="%H:%M", domain=SERIES, colors=SERIES_COLORS):
    """Step line chart with a fixed colour per series and a hover tooltip."""
    return (
        alt.Chart(df)
        .mark_line(interpolate="step-after", strokeWidth=2)
        .encode(
            x=alt.X(x, title=x_title, axis=alt.Axis(format=x_format)),
            y=alt.Y(y, title=y_title),
            color=alt.Color(color, scale=color_scale(domain, colors), legend=alt.Legend(orient="top", title=None)),
            tooltip=[alt.Tooltip(x, format=x_format), color, y],
        )
        .properties(height=height)
    )


def busy_profile_sim(sim, date):
    """Trucks busy de-icing per minute in a simulated day (05:00 until 03:00 next day)."""
    minutes = np.arange(5 * 60, 27 * 60)
    busy = np.zeros(len(minutes))
    done = sim.dropna(subset=["start"])
    for start, proc, trucks in zip(done["start"], done["proc"], done["trucks"]):
        busy[(minutes >= start) & (minutes < start + proc)] += trucks
    return pd.Series(busy, index=pd.Timestamp(date) + pd.to_timedelta(minutes, unit="m"))
