"""Explanation of the model, its calibration and its assumptions."""

import streamlit as st

st.title("How the model works")

st.markdown("""
**Question:** how many cancellations can a handler avoid **on its own**, by planning its own trucks better,
without any collaboration with the other handler?

The model replays every day from the data (Dec 2021 – Dec 2023), separately for SwissPort and AviaPartner.
""")

with st.container(border=True):
    st.markdown("""
**Rules of the simulation**

- A flight is ready for de-icing at its **scheduled departure time** (in the data, de-icing never starts earlier).
- A narrow-body takes **1 truck**, a wide-body **2 trucks**.
- **De-icing duration:** as observed for flights that were de-iced; for cancelled flights the median of their aircraft type that day.
- After each de-icing a truck is unavailable for the **changeover time** (driving, refilling).
- A **short-haul** flight that hasn't started after the maximum wait is **cancelled**.
  **Long-haul** flights are never cancelled, as in the data (0 of 693).
- The **queue order** decides which waiting flight the next free truck serves.
""")

st.subheader("Calibration")
st.markdown("""
The changeover time is not in the data. We chose the value at which *Simulated today* (trucks as actually running,
long-haul first) produces as many cancellations as reality:
""")
st.table({
    "Cancel after": ["120 min", "180 min", "240 min"],
    "Calibrated changeover": ["3 min", "6 min", "9 min"],
    "Simulated today (20 bad days)": [1828, 1860, 1894],
    "Actual": [1863, 1863, 1863],
})
st.markdown("Per day the correlation between simulated and actual cancellations is 0.997 (at 180 min).")

st.subheader("Main findings")
st.markdown("""
1. **As long as long-haul goes first, the queue order barely changes cancellations.** Every truck is busy on a bad day.
   The order does change the waiting time (shortest job first: about −40 %). Moving long-haul to the back saves many
   short-haul flights, but leaves long-haul waiting for hours: see *Queue orders*.
2. **What helps: getting more out of your own trucks.** Run all trucks on bad days (AviaPartner ran only 2–3 of 4
   on 6 of the 20 bad days) and shorten the changeover. Together about −24 % cancellations; moderate days almost free.
3. **Extreme days cannot be solved by one handler alone.** Demand is about twice the capacity:
   that's where the collaboration case comes in.
""")

st.subheader("Assumptions and limits")
st.markdown("""
- The maximum wait (who cancels, from what delay?) is an open question: try 120, 180 and 240 min.
- The changeover is a catch-all for all time lost between two aircraft, not a measured driving time.
- Trucks running per day are estimated from the most trucks seen busy at the same moment.
- The data has no de-icing location (stand or remote platform).
- The flight data looks generated: the same 598-flight schedule every day.
""")
