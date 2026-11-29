import duckdb
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Group 8 - Last-Mile Delivery Dashboard", layout="wide")
st.title("Last-Mile Delivery: where deliveries fail and who spends")
st.caption(
    "Simulated data (OPAN 3257 Track D dataset). Every number below comes from a "
    "query in our Colab notebook, run here with DuckDB over the raw CSV files."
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
    """Expandable table under a chart, with a CSV download button (new)."""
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

# Overall failure rate with no filters, so the headline can show how the selection compares (new)
overall_failure_rate = run(f"""
    SELECT ROUND(100.0 * AVG(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 2) AS fail_rate
    FROM '{ATTEMPTS}'
    WHERE attempt_number = 1
""")["fail_rate"].iloc[0]

c1, c2, c3 = st.columns(3)
c1.metric("Total failure rate (first attempts)", f"{failure_rate:.2f}%",
          delta=f"{failure_rate - overall_failure_rate:+.2f} pts vs. all packages", delta_color="inverse")
c2.metric("Average customer spend", f"${avg_spend:,.2f}")
c3.metric("Total packages listed", f"{int(total_packages):,}")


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

# By hour run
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


# ---------- customer lifetime value by customer type (Caroline's query) ----------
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
        WHERE {FILTER}
        GROUP BY p.customer_id, c.customer_type
    )
    SELECT customer_type,
           COUNT(*) AS customers,
           ROUND(AVG(total_value), 2) AS avg_lifetime_value
    FROM customer_stats
    GROUP BY customer_type
    ORDER BY customer_type
""")

# ---------- charts ----------
left, right = st.columns(2)
with left:
    st.subheader("Packages needing 2+ delivery attempts, by service level")
    st.bar_chart(redelivery, x="service_level", y="redelivery_pct")
    show_data(redelivery, "redelivery_by_service_level.csv")
with right:
    st.subheader("First-attempt failure rate by time of day (%)")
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

st.subheader("Average customer lifetime value by customer type")
st.bar_chart(clv, x="customer_type", y="avg_lifetime_value")
show_data(clv, "lifetime_value_by_customer_type.csv")
st.header("Recommendations")
st.markdown(
    """
1. **Focus failure reduction on same-day delivery.** Same-day packages need a second
   attempt far more often than next-day or standard packages, so fixing same-day
   failures removes the most redeliveries.
2. **Don't rely on rescheduling by time of day.** Failure and not-home rates are about
   the same in every time band, so shifting delivery windows is unlikely to help. Look at
   route-level and depot-level causes instead.
3. **Treat business and residential customers as equally valuable.** Average lifetime
   value per customer is comparable across types, so retention and service efforts
   should not favor one type over the other.
"""
)
