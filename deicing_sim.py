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
            "seats": day["AVG_SEAT_QTY"],
            "actual_cancelled": day["cancelled_ice"],
            "actual_wait": day["wait_min"],
        },
        index=day.index,
    ).sort_values("ready")


# --------------------------------------------------------------- policies
# A policy puts the waiting requests in serving order:
#     policy(waiting, rows, now, n_trucks, changeover) -> list of request ids, first served first
# where `rows` maps an id to its request (a dict, including its `deadline` = ready + max_wait).
# Most policies just sort on a key of one request: write those with `by_key`.


def by_key(key):
    """Policy that serves the request with the smallest key(request, now) first."""
    return lambda waiting, rows, now, n_trucks, changeover: sorted(waiting, key=lambda i: key(rows[i], now))


def truck_minutes(r):
    """Size of a de-icing job: its duration times the trucks it needs."""
    return r["proc"] * r["trucks"]


def moore_hodgson(waiting, rows, now, n_trucks, changeover):
    """Long-haul first, then Moore-Hodgson: as many short-haul flights on time as possible.

    Plan the short-haul flights by deadline; whenever one would start too late, move the
    largest job planned so far to the back. Replanned at every event. It is a heuristic here:
    the fleet is treated as one fast truck, and flights still to come are unknown.
    """
    work = {i: (rows[i]["proc"] + changeover) * rows[i]["trucks"] / n_trucks for i in waiting}
    by_ready = sorted(waiting, key=lambda i: rows[i]["ready"])
    long_haul = [i for i in by_ready if rows[i]["long_haul"]]
    keep, late = [], []
    end = now + sum(work[i] for i in long_haul)
    for i in by_ready:
        if rows[i]["long_haul"]:
            continue
        keep.append(i)
        end += work[i]
        while keep and end - work[keep[-1]] > rows[keep[-1]]["deadline"]:
            largest = max(keep, key=work.get)
            keep.remove(largest)
            late.append(largest)
            end -= work[largest]
    return long_haul + keep + late


URGENT_MIN = 30  # "urgent": fewer minutes than this left before cancellation
BLEND_WEIGHT = 0.2  # truck-minutes of job size that one minute of earlier arrival is worth

POLICIES = {
    "FCFS": by_key(lambda r, now: (r["ready"],)),
    "Long-haul first (current practice)": by_key(lambda r, now: (not r["long_haul"], not r["wide_body"], r["ready"])),
    "Shortest job first": by_key(lambda r, now: (not r["long_haul"], truck_minutes(r), r["ready"])),
    "Newest first": by_key(lambda r, now: (not r["long_haul"], -r["ready"])),
    "Longest job first": by_key(lambda r, now: (not r["long_haul"], -truck_minutes(r), r["ready"])),
    "Earliest deadline first": by_key(lambda r, now: (not r["long_haul"], r["deadline"])),
    "Highest response ratio": by_key(lambda r, now: (not r["long_haul"], -(now - r["ready"] + r["proc"]) / r["proc"])),
    "Shortest job, urgent first": by_key(
        lambda r, now: (not r["long_haul"], r["deadline"] - now > URGENT_MIN, truck_minutes(r), r["ready"])
    ),
    "FCFS / shortest job blend": by_key(lambda r, now: (not r["long_haul"], truck_minutes(r) + BLEND_WEIGHT * r["ready"])),
    "Moore-Hodgson": moore_hodgson,
    "Shortest job, no long-haul priority": by_key(lambda r, now: (truck_minutes(r), r["ready"])),
    "Long-haul last, then FCFS": by_key(lambda r, now: (r["long_haul"], r["ready"])),
    "Long-haul last, then shortest job": by_key(lambda r, now: (r["long_haul"], truck_minutes(r), r["ready"])),
}


def random_order(ids, seed):
    """Long-haul first, then a random order: the baseline a real queue order should beat.

    Not in POLICIES, because it is a baseline and not a plan. Every flight in `ids` draws one number up front,
    so its place in the queue stays the same during the day and a seed always gives the same result.
    """
    draw = dict(zip(ids, np.random.default_rng(seed).random(len(ids))))
    return lambda waiting, rows, now, n_trucks, changeover: sorted(
        waiting, key=lambda i: (not rows[i]["long_haul"], draw[i])
    )


# ------------------------------------------------------------- simulation


def simulate(requests, n_trucks, policy, max_wait=180, changeover=0):
    """Event-driven simulation of one handler's de-icing queue.

    requests  output of build_requests
    n_trucks  trucks available all day
    policy    a function from POLICIES (or your own: see `by_key`)
    max_wait  minutes after scheduled departure at which a waiting flight is cancelled
    changeover  minutes a truck is unavailable after each de-icing (driving, refilling fluid)

    Returns `requests` with columns start, wait, cancelled.

    Two rules follow what the data shows (0 of 693 long-haul flights were cancelled):
    - long-haul flights are never cancelled, whatever their wait;
    - when a long-haul flight is next in line but needs more trucks than are free, the free
      trucks are kept for it. Otherwise the next flight that fits is served, so trucks are not
      left idle.
    """
    rows = requests.assign(deadline=requests["ready"] + max_wait).to_dict("index")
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

        for i in policy(waiting, rows, now, n_trucks, changeover):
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


def long_haul_late(result, max_wait=180):
    """Long-haul flights that waited longer than `max_wait`. The model never cancels them,
    so without this count a policy that leaves them waiting looks better than it is."""
    return int((result["long_haul"] & (result["wait"] > max_wait)).sum())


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
