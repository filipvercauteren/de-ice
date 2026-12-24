# De-icing at Brussels Airport: queue optimisation per handler

Data science course project (Syntra). Group: Peter, Filip Vercauteren, Sam Peeters, Ebo Botchway.
This repository holds Filip's part: the **queue optimisation case**.

**Question:** on bad winter days, how many cancellations can a de-icing handler (SwissPort, AviaPartner) avoid
**on its own**, by planning its own trucks better, without collaborating with the other handler?

## Main findings

A simulation replays every day of two years (Dec 2021 – Dec 2023) per handler. It is calibrated so that
"today's practice" reproduces the real cancellations (1,860 simulated vs 1,863 actual; per day r = 0.997).

1. **As long as long-haul flights go first, the queue order barely changes cancellations.** On a bad day every truck
   is busy. The order does change waiting time (shortest job first: about −40 %). Moving long-haul to the back does
   change the number: 853 short-haul cancellations instead of 1,860. But 464 of the 693 long-haul flights then wait more
   than 180 min (65 today). Counting those too, the total drops by about 32 % (1,925 → 1,317), but the seats
   on those flights by only 12 %. Today's order already beats a random one (long-haul first, the rest at random:
   about 2,080 in total, against 1,925 today and 1,866 for the best order). The app page *Queue orders* and the simulation notebook compare 13 orders.
2. **Getting more out of your own trucks does help.** Running all trucks on bad days (AviaPartner ran only 2–3 of
   its 4 on 6 of the 20 bad days) and a shorter changeover between two aircraft (6 → 3 min) together cut
   cancellations by about 24 % (1,860 → 1,408). Moderate days become almost free of cancellations (168 → 10).
3. **Extreme days cannot be solved by one handler alone** (1,692 → 1,398): demand is about twice the capacity.
   That is the starting point for the collaboration case worked out by the rest of the group.

## Contents

| Path | What |
|---|---|
| `deicing_sim.py` | Data loading and the event-driven queue simulation (plain functions) |
| `01_data_exploration.ipynb` | Data checks, two-year overview, trucks actually running per day |
| `02_queue_simulation.ipynb` | Calibration, queue orders, capacity scenarios, zoomed in / zoomed out, sensitivity |
| `streamlit_app.py`, `app_common.py`, `app_pages/` | Interactive app to try your own scenarios |
| `figures/` | Charts from the notebooks |
| `data/final_flights.parquet`, `data/weather.parquet` | The case data in compact form |

## Run it

```bash
pip install -r requirements.txt
streamlit run streamlit_app.py      # the app, at http://localhost:8501
jupyter lab                         # the notebooks
```

The code reads the Parquet files in `data/`. If you have the original `final_flights.csv` and `weather.xlsx`
instead, put them in `data/` and run `python -c "import deicing_sim; deicing_sim.convert_to_parquet()"`.

## Model in short

- A flight is ready for de-icing at its scheduled departure time.
- A narrow-body takes 1 truck, a wide-body 2. De-icing durations come from the data.
- After each de-icing a truck is unavailable for a changeover time (driving, refilling): calibrated at 6 min.
- A short-haul flight that has waited 180 min is cancelled; long-haul flights are never cancelled (as in the data).
- Assumptions to keep in mind: the cancellation threshold is an open question (120 and 240 min are tested too),
  the changeover is a catch-all rather than a measured time, and the data has no de-icing location (stand or remote).

## Data

Case data from the Brussels Airport de-icing case (ORTEC bootcamp), used for this course. The flight schedule is
the same 598 departures every day, so the data looks generated rather than raw operational data.
