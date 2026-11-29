import duckdb
import pandas as pd
import streamlit as st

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


# ---------- headline numbers ----------
# Total failure rate = share of FIRST delivery attempts that failed (same definition as query 2.4)
failure_rate = run(f"""
    SELECT ROUND(100.0 * AVG(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 2) AS fail_rate
    FROM '{ATTEMPTS}'
    WHERE attempt_number = 1
""")["fail_rate"].iloc[0]

# Average customer spend = average of each customer's total declared value (same as query 2.3)
avg_spend = run(f"""
    SELECT AVG(customer_total) AS avg_spend
    FROM (
        SELECT SUM(declared_value) AS customer_total
        FROM '{PACKAGES}'
        GROUP BY customer_id
    )
""")["avg_spend"].iloc[0]

total_packages = run(f"SELECT COUNT(*) AS n FROM '{PACKAGES}'")["n"].iloc[0]

c1, c2, c3 = st.columns(3)
c1.metric("Total Packages Listed", f"{int(total_packages):,}")
c2.metric("Total First-Attempt Failure Rate", f"{failure_rate:.2f}%")
c3.metric("Average Customer Spend", f"${avg_spend:,.2f}")

# ---------- query 2.2: redelivery rate by service level ----------
redelivery = run(f"""
    SELECT p.service_level,
           ROUND(100.0 * COUNT(redelivered.package_id) / COUNT(*), 1) AS redelivery_pct
    FROM '{PACKAGES}' p
    LEFT JOIN (
        SELECT package_id
        FROM '{ATTEMPTS}'
        GROUP BY package_id
        HAVING COUNT(package_id) >= 2
    ) AS redelivered
      ON redelivered.package_id = p.package_id
    GROUP BY p.service_level
    ORDER BY redelivery_pct DESC
""")

# ---------- query 2.4: first-attempt failure rate by time of day ----------
# The "1:", "2:" prefixes keep the time bands in order on the x-axis.
by_time = run(f"""
     SELECT CASE
             WHEN CAST(strftime('%H', attempt_ts) AS INTEGER) < 11 THEN '1: Morning (<11)'
             WHEN CAST(strftime('%H', attempt_ts) AS INTEGER) < 14 THEN '2: Midday (11-14)'
             WHEN CAST(strftime('%H', attempt_ts) AS INTEGER) < 17 THEN '3: Afternoon (14-17)'
             ELSE '4: Evening (17+)'
           END AS time_band,
           CAST(strftime('%H', attempt_ts) AS INTEGER) AS hour_of_day,
           COUNT(*) AS first_attempts,
           ROUND(100.0 * AVG(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 2) AS fail_rate_p,
           ROUND(100.0 * AVG(CASE WHEN failure_reason = 'not_home' THEN 1 ELSE 0 END), 2) AS not_home_p
    FROM '{ATTEMPTS}'
    WHERE attempt_number = 1
    GROUP BY time_band, hour_of_day
    HAVING COUNT(*) >= 40
    ORDER BY time_band, hour_of_day
""")

# ---------- customer monthly value by customer type (Caroline's query) ----------
# Per-customer total value (average purchase value x purchase frequency), then averaged by customer type.
clv = run(f"""
    WITH customer_stats AS (
        SELECT p.customer_id,
               c.customer_type,
               AVG(p.declared_value) AS average_purchase_value,
               COUNT(*) AS purchase_frequency,
               SUM(p.declared_value) AS total_value
        FROM '{PACKAGES}' p
        JOIN '{CUSTOMERS}' c ON p.customer_id = c.customer_id
        GROUP BY p.customer_id, c.customer_type
    )
    SELECT customer_type,
           COUNT(*) AS customers,
           ROUND(AVG(total_value), 2) AS avg_monthly_spend
    FROM customer_stats
    GROUP BY customer_type
    ORDER BY customer_type
""")

# ---------- charts ----------
left, right = st.columns(2)
with left:
    st.subheader("Packages Needing 2+ Delivery Attempts, by Service Level (%)")
    st.bar_chart(redelivery, x="service_level", y="redelivery_pct")
with right:
    st.subheader("First-attempt Failure Rate by Time of Day (%)")
    st.line_chart(by_time, x="hour_of_day", y=["all_failures_pct", "not_home_pct"])

st.subheader("Average Customer Monthly Spend by Customer Type")
st.bar_chart(clv, x="customer_type", y="avg_monthly_spend")

st.header("Recommendations")
st.markdown(
    """
1. **Focus failure reduction on same-day delivery.** Same-day packages need a second
   attempt far more often than next-day or standard packages, so fixing same-day
   failures removes the most redeliveries.
2. **Don't rely on rescheduling by time of day.** Failure and not-home rates are about
   the same in every time band, so shifting delivery windows is unlikely to help. Look at
   route-level and depot-level causes instead.
3. **Treat business and residential customers as equally valuable.** Average montly spend per customer is comparable across types, so retention and service efforts
   should not favor one type over the other.
"""
)
