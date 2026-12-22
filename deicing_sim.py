"""De-icing queue simulation for one handler, without collaboration (angle A).

Each handler (SwissPort, AviaPartner) de-ices only its own flights with its own trucks.
A flight is ready for de-icing at its scheduled departure time. If it has not started
de-icing `max_wait` minutes later, it is cancelled. A dispatch policy decides which
waiting flight the next free truck(s) serve.

Everything is plain functions on pandas DataFrames: load -> build requests -> simulate.
"""

import heapq
from pathlib import Path

import numpy as np
import pandas as pd

DATA_DIR = Path(__file__).parent / "data"
HANDLERS = ("AviaPartner", "SwissPort")
NOMINAL_TRUCKS = {"AviaPartner": 4, "SwissPort": 10}
WIDE_BODY_SUBTYPES = {"D", "E", "F"}


# ---------------------------------------------------------------- loading


FLIGHTS_CSV = DATA_DIR / "final_flights.csv"
FLIGHTS_PARQUET = DATA_DIR / "final_flights.parquet"
WEATHER_XLSX = DATA_DIR / "weather.xlsx"
WEATHER_PARQUET = DATA_DIR / "weather.parquet"
TIME_COLUMNS = ["SCHEDULED_LOCAL_DTTM", "BLOCK_TIME", "DEPARTURE_TIME", "DE_ICING_START", "DATE"]


def read_flights_csv(path=FLIGHTS_CSV):
    """The original export: '#MV' means missing, decimals use a comma."""
    f = pd.read_csv(path, na_values=["#MV"], decimal=",", low_memory=False)
    return f.assign(**{col: pd.to_datetime(f[col]) for col in TIME_COLUMNS})


def read_raw_flights():
    """Raw flight rows: from the Parquet file if present, otherwise from the original CSV."""
    return pd.read_parquet(FLIGHTS_PARQUET) if FLIGHTS_PARQUET.exists() else read_flights_csv()


def read_raw_weather():
    return pd.read_parquet(WEATHER_PARQUET) if WEATHER_PARQUET.exists() else pd.read_excel(WEATHER_XLSX)


def convert_to_parquet():
    """Write compact Parquet copies of the flight and weather data (run once)."""
    read_flights_csv().to_parquet(FLIGHTS_PARQUET, index=False, compression="zstd")
    pd.read_excel(WEATHER_XLSX).to_parquet(WEATHER_PARQUET, index=False, compression="zstd")
    return FLIGHTS_PARQUET, WEATHER_PARQUET


def load_flights():
    """Flight rows with derived columns.

    Derived columns:
      need_deicing   flight is assigned to a de-icing handler that day
      deiced         de-icing actually started
      cancelled_ice  needed de-icing but never got it (= cancelled for de-icing)
      wait_min       de-icing start minus scheduled departure
      proc_min       de-icing duration = departure - de-icing start - driving - taxi
      wide_body      aircraft subtype D/E/F
    """
    f = read_raw_flights()
    minutes = lambda a, b: (f[a] - f[b]).dt.total_seconds() / 60
    return f.assign(
        need_deicing=f["DE_ICING_COMPANY"].notna(),
        deiced=f["DE_ICING_START"].notna(),
        cancelled_ice=f["DE_ICING_COMPANY"].notna() & f["DE_ICING_START"].isna(),
        wait_min=minutes("DE_ICING_START", "SCHEDULED_LOCAL_DTTM"),
        proc_min=minutes("DEPARTURE_TIME", "DE_ICING_START") - f["DRIVING_TIME"] - f["TAXI_TIME"],
        wide_body=f["SUBTYPE"].isin(WIDE_BODY_SUBTYPES),
        long_haul=f["LONG_HAUL_IND"].eq("L"),
    )


def load_weather():
    w = read_raw_weather()
    return w.assign(DATE=pd.to_datetime(w["Datetime"])).drop(columns="Datetime").set_index("DATE")


def daily_summary(flights, weather=None):
    """One row per day: de-icing demand and cancellations per handler."""
    need = flights[flights["need_deicing"]]
    by_handler = (
        need.groupby(["DATE", "DE_ICING_COMPANY"])
        .agg(need=("need_deicing", "size"), cancelled=("cancelled_ice", "sum"))
        .unstack("DE_ICING_COMPANY", fill_value=0)
    )
    by_handler.columns = [f"{m}_{'AP' if h == 'AviaPartner' else 'SP'}" for m, h in by_handler.columns]
    days = pd.DataFrame(index=pd.Index(sorted(flights["DATE"].unique()), name="DATE"))
    out = days.join(by_handler).fillna(0).astype(int)
    out["need"] = out["need_AP"] + out["need_SP"]
    out["cancelled"] = out["cancelled_AP"] + out["cancelled_SP"]
    out["day_type"] = np.select(
        [out["cancelled"] == 0, out["need"] >= 400], ["no cancellations", "extreme"], "moderate"
    )
    return out.join(weather) if weather is not None else out


# ------------------------------------------------------ observed truck use


def busy_profile(flights, date, handler, start="05:00", hours=22):
    """Trucks busy de-icing per minute (observed), for one handler on one day.

    A narrow-body counts as 1 truck, a wide-body as 2 (de-icing on stand).
    """
    g = flights[(flights["DATE"] == date) & (flights["DE_ICING_COMPANY"] == handler) & flights["deiced"]]
    idx = pd.date_range(pd.Timestamp(date) + pd.Timedelta(start + ":00"), periods=hours * 60, freq="min")
    busy = np.zeros(len(idx))
    ends = g["DE_ICING_START"] + pd.to_timedelta(g["proc_min"], unit="m")
    for s, e, wide in zip(g["DE_ICING_START"], ends, g["wide_body"]):
        busy[(idx >= s) & (idx < e)] += 2 if wide else 1
    return pd.Series(busy, index=idx, name=handler)


def observed_trucks(flights, date, handler):
    """Most trucks busy at the same moment: a proxy for the trucks actually running that day."""
    profile = busy_profile(flights, date, handler, start="00:00", hours=27)
    return int(profile.max())


# ------------------------------------------------------- simulation input


def build_requests(flights, date, handler):
    """De-icing requests of one handler on one day, ready for `simulate`.

    Processing time: observed for flights that were de-iced. For cancelled flights it is
    unknown, so they get the median of that day's served flights of the same subtype and
    handler (falling back to the overall median of the subtype).
    """
    day = flights[(flights["DATE"] == date) & (flights["DE_ICING_COMPANY"] == handler)].copy()
    served = flights[flights["deiced"]]
    day_median = served[(served["DATE"] == date) & (served["DE_ICING_COMPANY"] == handler)].groupby("SUBTYPE")["proc_min"].median()
    all_median = served.groupby("SUBTYPE")["proc_min"].median()
    fallback = day["SUBTYPE"].map(day_median).fillna(day["SUBTYPE"].map(all_median))
    midnight = pd.Timestamp(date)
    return pd.DataFrame(
        {
            "ready": (day["SCHEDULED_LOCAL_DTTM"] - midnight).dt.total_seconds() / 60,
            "proc": day["proc_min"].fillna(fallback),
            "trucks": np.where(day["wide_body"], 2, 1),
            "long_haul": day["long_haul"],
            "wide_body": day["wide_body"],
            "subtype": day["SUBTYPE"],
            "actual_cancelled": day["cancelled_ice"],
            "actual_wait": day["wait_min"],
        },
        index=day.index,
    ).sort_values("ready")


# --------------------------------------------------------------- policies
# A policy maps a waiting request (a row as dict) and the current time to a sort key:
# the request with the smallest key is served first.

POLICIES = {
    "FCFS": lambda r, now: (r["ready"],),
    "Long-haul first (current practice)": lambda r, now: (not r["long_haul"], not r["wide_body"], r["ready"]),
    "Shortest job first": lambda r, now: (not r["long_haul"], r["proc"] * r["trucks"], r["ready"]),
    "Newest first": lambda r, now: (not r["long_haul"], -r["ready"]),
}


# ------------------------------------------------------------- simulation


def simulate(requests, n_trucks, policy, max_wait=180, changeover=0):
    """Event-driven simulation of one handler's de-icing queue.

    requests  output of build_requests
    n_trucks  trucks available all day
    policy    a function from POLICIES (or your own with the same signature)
    max_wait  minutes after scheduled departure at which a waiting flight is cancelled
    changeover  minutes a truck is unavailable after each de-icing (driving, refilling fluid)

    Returns `requests` with columns start, wait, cancelled.

    Two rules follow what the data shows (0 of 693 long-haul flights were cancelled):
    - long-haul flights are never cancelled, whatever their wait;
    - when a long-haul flight is next in line but needs more trucks than are free, the free
      trucks are kept for it. Otherwise the next flight that fits is served, so trucks are not
      left idle.
    """
    rows = requests.to_dict("index")
    arrivals = sorted(rows, key=lambda i: rows[i]["ready"])
    free_at = []  # heap of (time a group of trucks frees up, number of trucks)
    free = n_trucks
    waiting = []
    start = {}
    cancel_time = {}
    now = 0.0
    a = 0

    while a < len(arrivals) or waiting:
        # next event: an arrival, a truck becoming free, or a waiting flight reaching max_wait
        candidates = []
        if a < len(arrivals):
            candidates.append(rows[arrivals[a]]["ready"])
        if free_at:
            candidates.append(free_at[0][0])
        short_haul_waiting = [i for i in waiting if not rows[i]["long_haul"]]
        if short_haul_waiting:
            candidates.append(min(rows[i]["ready"] + max_wait for i in short_haul_waiting))
        now = max(now, min(candidates))

        while a < len(arrivals) and rows[arrivals[a]]["ready"] <= now:
            waiting.append(arrivals[a])
            a += 1
        while free_at and free_at[0][0] <= now:
            free += heapq.heappop(free_at)[1]
        for i in [i for i in waiting if not rows[i]["long_haul"] and now - rows[i]["ready"] >= max_wait]:
            waiting.remove(i)
            cancel_time[i] = now

        for i in sorted(waiting, key=lambda i: policy(rows[i], now)):
            need = min(rows[i]["trucks"], n_trucks)
            if need <= free:
                waiting.remove(i)
                start[i] = now
                free -= need
                heapq.heappush(free_at, (now + rows[i]["proc"] + changeover, need))
            elif rows[i]["long_haul"]:
                break  # keep the free trucks for this long-haul flight

    out = requests.copy()
    out["start"] = pd.Series(start, dtype=float)
    out["wait"] = out["start"] - out["ready"]
    out["cancelled"] = out["start"].isna()
    out["cancel_time"] = pd.Series(cancel_time, dtype=float)
    return out


def summarize(result):
    """Key figures of one simulated (or actual) day."""
    served = result[~result["cancelled"]]
    return {
        "flights": len(result),
        "cancelled": int(result["cancelled"].sum()),
        "cancelled_long_haul": int((result["cancelled"] & result["long_haul"]).sum()),
        "mean_wait_served": round(served["wait"].mean(), 1) if len(served) else np.nan,
        "max_wait_served": round(served["wait"].max(), 1) if len(served) else np.nan,
    }


def compare_policies(flights, dates, handlers=HANDLERS, trucks="nominal", max_wait=180, changeover=0, policies=POLICIES):
    """Simulate every policy for every (date, handler) and put it next to reality.

    trucks: "nominal" (SP 10 / AP 4), "observed" (the most trucks seen running that day),
            or a dict {handler: n}.
    """
    rows = []
    for date in dates:
        for handler in handlers:
            req = build_requests(flights, date, handler)
            if req.empty:
                continue
            n = (
                NOMINAL_TRUCKS[handler] if trucks == "nominal"
                else observed_trucks(flights, date, handler) if trucks == "observed"
                else trucks[handler]
            )
            actual = req.assign(cancelled=req["actual_cancelled"], wait=req["actual_wait"])
            rows.append({"date": date, "handler": handler, "trucks": n, "policy": "Actual", **summarize(actual)})
            for name, policy in policies.items():
                sim = simulate(req, max(n, 1), policy, max_wait, changeover)
                rows.append({"date": date, "handler": handler, "trucks": n, "policy": name, **summarize(sim)})
    return pd.DataFrame(rows)
