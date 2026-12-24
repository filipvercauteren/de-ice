"""De-icing at Brussels Airport: queue optimisation per handler (no collaboration).

Run with:  /home/filip/anaconda3/bin/streamlit run streamlit_app.py
"""

import streamlit as st

from app_common import CALIBRATED_CHANGEOVER, CURRENT_PRACTICE, QUEUE_ORDERS

st.set_page_config(page_title="De-icing simulation", page_icon=":material/ac_unit:", layout="wide")

with st.sidebar:
    st.markdown("**Your scenario**")
    st.caption("Each handler uses only its own trucks. Change the settings and press *Simulate*.")
    with st.form("scenario"):
        st.segmented_control(
            "Trucks per handler",
            ["As actually running", "Set number"],
            default="Set number",
            required=True,
            key="trucks_mode",
            help="'As actually running' uses the most trucks seen busy at once that day.",
        )
        st.slider("AviaPartner trucks", 1, 10, 4, key="trucks_AP", help="Contract: 4 (open basket)")
        st.slider("SwissPort trucks", 1, 20, 10, key="trucks_SP", help="Contract: 10 (5 closed, 5 open basket)")
        st.slider(
            "Changeover (min)", 0, 15, 3, key="changeover",
            help="Minutes a truck is unavailable between two aircraft: driving, refilling. Calibrated today: 6 min.",
        )
        st.segmented_control(
            "Cancel short-haul after (min)", list(CALIBRATED_CHANGEOVER), default=180, required=True, key="max_wait",
            help="Waiting time after scheduled departure at which a short-haul flight is cancelled. Long-haul is never cancelled.",
        )
        st.selectbox(
            "Queue order", QUEUE_ORDERS, index=QUEUE_ORDERS.index(CURRENT_PRACTICE), key="policy",
            help="Random is a baseline, not a plan: one fixed random order, with long-haul first.",
        )
        st.form_submit_button("Simulate", icon=":material/play_arrow:", type="primary", width="stretch")
    st.caption(
        "*Simulated today* is the calibrated model of current practice: trucks as actually running, "
        "long-haul first, changeover calibrated to reality."
    )

page = st.navigation(
    [
        st.Page("app_pages/day.py", title="One day", icon=":material/today:", default=True),
        st.Page("app_pages/two_years.py", title="Two years", icon=":material/timeline:"),
        st.Page("app_pages/queue_orders.py", title="Queue orders", icon=":material/format_list_numbered:"),
        st.Page("app_pages/model.py", title="How the model works", icon=":material/info:"),
    ]
)
page.run()
