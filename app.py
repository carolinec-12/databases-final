import duckdb
import pandas as pd
import streamlit as st
import altair as alt

st.set_page_config(page_title="Group 8 - Last-Mile Delivery Dashboard", layout="wide")
st.title("Last-Mile Delivery: Where Deliveries Fail and Who Spends")
st.caption(
    "Citation: OPAN 3257 Track D synthetic last-mile delivery dataset (Mar 2026), generated for Georgetown University, McDonough School of Business, Course provided; not real operational data."
)

# The raw CSVs live in the repo's data/ folder.
PACKAGES = "packages.csv"
ATTEMPTS = "delivery_attempts.csv"
CUSTOMERS = "customers.csv"


@st.cache_data
def run(sql):
    return duckdb.sql(sql).df()

#  sidebar filters 
st.sidebar.header("Filters")
service_levels = st.sidebar.multiselect(
    "Service level", ["same_day", "next_day", "standard"], default=["same_day", "next_day", "standard"]
)
customer_types = st.sidebar.multiselect(
    "Customer type", ["business", "residential"], default=["business", "residential"]
)
min_hour_volume = st.sidebar.slider(
    "Minimum first attempts per hour (hourly chart)", 0, 300, 100, step=10,
    
)

if not service_levels or not customer_types:
    st.warning("Select at least one service level and one customer type in the sidebar.")
    st.stop()


def sql_list(values):
# Turns a list of values into a SQL IN clause string.
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"

FILTER = f"p.service_level IN {sql_list(service_levels)} AND c.customer_type IN {sql_list(customer_types)}"

def show_data(df, filename):
# expandable table and a csv button 
    with st.expander("See the data"):
        st.dataframe(df, hide_index=True)
        st.download_button("Download CSV", df.to_csv(index=False), file_name=filename, mime="text/csv")

# ---------- headline numbers ----------
# Total failure rate = share of FIRST delivery attempts that failed (same definition as query 2.4)
failure_rate = run(f"""
    SELECT ROUND(100.0 * AVG(CASE WHEN a.status = 'failed' THEN 1 ELSE 0 END), 2) AS fail_rate
    FROM '{ATTEMPTS}' a
    JOIN '{PACKAGES}' p ON a.package_id = p.package_id
    JOIN '{CUSTOMERS}' c ON p.customer_id = c.customer_id
    WHERE a.attempt_number = 1 AND {FILTER}
""")["fail_rate"].iloc[0]

# Average customer spend = average of each customer's total declared value (same as query 2.3)
avg_spend = run(f"""
    SELECT AVG(customer_total) AS avg_spend
    FROM (
        SELECT SUM(p.declared_value) AS customer_total
        FROM '{PACKAGES}' p
        JOIN '{CUSTOMERS}' c ON p.customer_id = c.customer_id
        WHERE {FILTER}
        GROUP BY p.customer_id
    )
""")["avg_spend"].iloc[0]

total_packages = run(f"""
    SELECT COUNT(*) AS n
    FROM '{PACKAGES}' p
    JOIN '{CUSTOMERS}' c ON p.customer_id = c.customer_id
    WHERE {FILTER}
""")["n"].iloc[0]



c1, c2, c3 = st.columns(3)
c1.metric("Total Packages Listed", f"{int(total_packages):,}")
c2.metric("Total First-Attempt Failure Rate", f"{failure_rate:.2f}%")
c3.metric("Average Customer Spend", f"${avg_spend:,.2f}")

# ---------- query 2.2: redelivery rate by service level ----------
redelivery = run(f"""
    SELECT p.service_level,
           ROUND(100.0 * COUNT(redelivered.package_id) / COUNT(*), 1) AS redelivery_pct
    FROM '{PACKAGES}' p
    JOIN '{CUSTOMERS}' c ON p.customer_id = c.customer_id
    LEFT JOIN (
        SELECT package_id
        FROM '{ATTEMPTS}'
        GROUP BY package_id
        HAVING COUNT(package_id) >= 2
    ) AS redelivered
      ON redelivered.package_id = p.package_id
    WHERE {FILTER}
    GROUP BY p.service_level
    ORDER BY redelivery_pct DESC
""")

# ---------- query 2.4: first-attempt failure rate by time of day ----------
# The "1:", "2:" prefixes keep the time bands in order on the x-axis.
by_time = run(f"""
    SELECT CASE
             WHEN hour(attempt_ts) < 11 THEN '1: Morning (<11)'
             WHEN hour(attempt_ts) < 14 THEN '2: Midday (11-14)'
             WHEN hour(attempt_ts) < 17 THEN '3: Afternoon (14-17)'
             ELSE '4: Evening (17+)'
           END AS time_band,
           COUNT(*) AS first_attempts,
           ROUND(100.0 * AVG(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 2) AS all_failures_pct,
           ROUND(100.0 * AVG(CASE WHEN failure_reason = 'not_home' THEN 1 ELSE 0 END), 2) AS not_home_pct
    FROM '{ATTEMPTS}' a
    JOIN '{PACKAGES}' p ON a.package_id = p.package_id
    JOIN '{CUSTOMERS}' c ON p.customer_id = c.customer_id
    WHERE attempt_number = 1 AND {FILTER}
    GROUP BY time_band
    ORDER BY time_band
""")

by_hour = run(f"""
    SELECT hour(attempt_ts) AS hour_of_day,
           COUNT(*) AS first_attempts,
           ROUND(100.0 * AVG(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 2) AS all_failures_pct,
           ROUND(100.0 * AVG(CASE WHEN failure_reason = 'not_home' THEN 1 ELSE 0 END), 2) AS not_home_pct
    FROM '{ATTEMPTS}' a
    JOIN '{PACKAGES}' p ON a.package_id = p.package_id
    JOIN '{CUSTOMERS}' c ON p.customer_id = c.customer_id
    WHERE attempt_number = 1 AND {FILTER}
    GROUP BY hour_of_day
    HAVING COUNT(*) >= {int(min_hour_volume)}
    ORDER BY hour_of_day
""")

# ---------- customer monthly value by customer type (Caroline's query) ----------
# Rank customers within each type by total value, keep the top 10, and show each one's average purchase value.
top_customers = run(f"""
    WITH customer_stats AS (
        SELECT p.customer_id,
               c.customer_type,
               AVG(p.declared_value) AS average_purchase_value,
               COUNT(*) AS purchase_frequency,
               SUM(p.declared_value) AS total_value
        FROM '{PACKAGES}' p
        JOIN '{CUSTOMERS}' c ON p.customer_id = c.customer_id
        WHERE {FILTER}
        GROUP BY p.customer_id, c.customer_type
    ),
    ranked AS (
        SELECT *,
               ROW_NUMBER() OVER (PARTITION BY customer_type ORDER BY total_value DESC) AS rank_in_type
        FROM customer_stats
    )
    SELECT customer_type,
           rank_in_type,
           customer_id,
           ROUND(average_purchase_value, 2) AS average_purchase_value,
           purchase_frequency,
           ROUND(total_value, 2) AS total_value
    FROM ranked
    WHERE rank_in_type <= 10
    ORDER BY customer_type, rank_in_type
""")

# ---------- charts ----------
left, right = st.columns(2)
with left:
    st.subheader("Packages Needing 2+ Delivery Attempts, by Service Level (%)")
    st.bar_chart(redelivery, x="service_level", y="redelivery_pct")
    show_data(redelivery, "redelivery_by_service_level.csv")
with right:
    st.subheader("First-attempt Failure Rate by Time of Day (%)")
    view = st.radio("Show by", ["Time band", "Hour"], horizontal=True)          
    if view == "Time band":
        st.line_chart(by_time, x="time_band", y=["all_failures_pct", "not_home_pct"])
        show_data(by_time, "failure_rate_by_time_band.csv")
    else:
        if by_hour.empty:
            st.info("No hour has enough attempts for this selection. Lower the minimum in the sidebar.")
        else:
            st.line_chart(by_hour, x="hour_of_day", y=["all_failures_pct", "not_home_pct"])
        show_data(by_hour, "failure_rate_by_hour.csv")

st.subheader("Average Purchase Value of the Top 10 Customers in Each Customer Type")
top_chart = (
    alt.Chart(top_customers)
    .mark_bar()
    .encode(
        x=alt.X("customer_type:N", title="Customer type", axis=alt.Axis(labelAngle=0)),
        xOffset=alt.XOffset("rank_in_type:O"),          # puts the 10 bars side by side within each type
        y=alt.Y("average_purchase_value:Q", title="Average purchase value ($)"),
        color=alt.Color("customer_type:N", legend=None),
        tooltip=["customer_type", "rank_in_type", "customer_id",
                 "average_purchase_value", "purchase_frequency", "total_value"],
    )
)
st.altair_chart(top_chart, use_container_width=True)
st.caption("Customers are ranked within each type by total value (Rank 1-10, left to right). Hover a bar to see each customer's corresponding stats.")
show_data(top_customers, "top10_customers_by_type.csv")

st.header("Recommendations")
st.markdown(
    """
1. **Focus failure reduction on same-day delivery:** Because same-day deliveries make up the largest percentage of packages requiring redelivery attempts,
focus on reducing failed attempts for same-day deliveries, looking into what specific route and driver variables might be impacting the success rate
for this service level specifically.
2. **Stabilize failure rates in the later half of the day:** Due to the erratic nature of failure rates in the second half of the day compared to the first,
direct more resources (i.e. drivers) to deliveries in the later half of the day and establish stricter delivery procedures during this time
with an aim of stabilizing failure rates.
3. **Prioritize the Business customer segment:** Target sales from customers in the Business segment, who consistently exhibit
higher total spend and purchase frequency than Residential customers.
4. **Minimize delays in Depots 3 and 5:** 9 out of 10 of the most delayed drivers come from Depots 3 and 5,
indicating a need to optimize delivery speed for packages coming from those depots specifically.
"""
)
