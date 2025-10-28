
# dq_dashboard_bigquery.py
import os
import streamlit as st
import pandas as pd
import plotly.express as px
from google.cloud import bigquery
from datetime import datetime

# =======================
# CONFIGURATION
# =======================
PROJECT_ID = "scalov"
CREDENTIALS_PATH = r"C:\Users\Vladyslav_Buzan\Downloads\scalov-2efd40d6aeca.json"
os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = CREDENTIALS_PATH

BQ_DATASET = "dq_demo_us"
DQ_RESULTS_VIEW = f"{PROJECT_ID}.{BQ_DATASET}.dq_results"
DQ_RULES_VIEW = f"{PROJECT_ID}.{BQ_DATASET}.dq_rules"
ROW_LIMIT = 10000


# =======================
# FUNCTIONS
# =======================
@st.cache_resource(ttl="4h")
def get_client():
    return bigquery.Client(project=PROJECT_ID)


@st.cache_data(ttl=300)
def sqlQuery(_client, query):
    try:
        return _client.query(query).to_dataframe()
    except Exception as e:
        st.error(f"Query failed: {e}")
        return pd.DataFrame()


def lower_columns(df):
    df.columns = [c.lower() for c in df.columns]
    return df


@st.cache_data(ttl=300)
def getAvailableTables():
    try:
        query = f"""
        SELECT table_name, table_schema, table_catalog 
        FROM `{PROJECT_ID}.{BQ_DATASET}.INFORMATION_SCHEMA.TABLES`
        WHERE table_name LIKE 'dq_rwi_%'
        ORDER BY table_catalog, table_schema, table_name
        LIMIT {ROW_LIMIT}
        """
        tables_df = sqlQuery(client, query)
        tables_df = lower_columns(tables_df)
        if not tables_df.empty:
            tables_df['display_name'] = tables_df.apply(
                lambda row: f"{row['table_catalog']}.{row['table_schema']}.{row['table_name']}",
                axis=1
            )
            tables_df['full_table_name'] = tables_df['display_name']
        return tables_df
    except Exception as e:
        st.error(f"Error fetching available tables: {str(e)}")
        return pd.DataFrame()


@st.cache_data(ttl=300)
def getTableData(table_name: str, limit: int = 1000):
    try:
        if not table_name or not table_name.replace('.', '').replace('_', '').isalnum():
            st.error("Invalid table name")
            return pd.DataFrame()
        query = f"SELECT * FROM `{table_name}` LIMIT {limit}"
        data = sqlQuery(client, query)
        return lower_columns(data)
    except Exception as e:
        st.error(f"Error fetching data from {table_name}: {str(e)}")
        return pd.DataFrame()


@st.cache_data(ttl=60)
def getTableInfo(table_name: str):
    try:
        # Parse table_name assuming format project.dataset.table
        parts = table_name.split('.')
        if len(parts) != 3:
            raise ValueError("Invalid table name format")
        project, dataset, table = parts

        count_query = f"SELECT COUNT(*) as row_count FROM `{table_name}`"
        row_count_df = sqlQuery(client, count_query)
        row_count_df = lower_columns(row_count_df)
        row_count = row_count_df.iloc[0]['row_count'] if not row_count_df.empty else 0

        columns_query = f"""
        SELECT column_name, data_type, is_nullable
        FROM `{project}.{dataset}.INFORMATION_SCHEMA.COLUMNS`
        WHERE table_name = '{table}'
        """
        columns_info = sqlQuery(client, columns_query)
        columns_info = lower_columns(columns_info)
        return {
            'row_count': row_count,
            'columns_info': columns_info
        }
    except Exception as e:
        st.error(f"Error getting table info for {table_name}: {str(e)}")
        return {'row_count': 0, 'columns_info': pd.DataFrame()}


def build_filter_sql(rule_group, data_asset):
    filters = []
    if rule_group != "All":
        filters.append(f"rr.rule_group = '{rule_group}'")
    if data_asset != "All":
        filters.append(f"rr.data_asset_name = '{data_asset}'")
    return " AND ".join(filters)


def get_list_index(options, value):
    if not value:
        return 0
    try:
        value_str = str(value)
        for i, option in enumerate(options):
            if str(option) == value_str:
                return i
        st.warning(f"⚠️ '{value}' not found. Using first option.")
        return 0
    except Exception:
        st.warning(f"⚠️ Invalid value: {value}. Using first option.")
        return 0


# =======================
# STREAMLIT APP
# =======================
st.set_page_config(layout="wide")
st.header("📊 DQ Explorer")

# URL parameter
url_run_id = st.query_params.get('run_id', '')

rule_id_value = 0

client = get_client()

# --- FILTERS ---
col1, col2, col3, col4 = st.columns(4)

# Rule Group filter
with col1:
    rule_group_query = f"SELECT DISTINCT rule_group FROM `{DQ_RULES_VIEW}` ORDER BY rule_group"
    rule_group_data = sqlQuery(client, rule_group_query)
    rule_group_data = lower_columns(rule_group_data)
    rule_group_options = ["All"] + rule_group_data['rule_group'].dropna().astype(str).tolist()
    selected_rule_group = st.selectbox(
        "Select Rule Group:",
        options=rule_group_options,
        help="Filter by rule group"
    )

# Data Asset filter
with col2:
    data_asset_query = f"SELECT DISTINCT data_asset_name FROM `{DQ_RULES_VIEW}` ORDER BY data_asset_name"
    data_asset_data = sqlQuery(client, data_asset_query)
    data_asset_data = lower_columns(data_asset_data)
    data_asset_options = ["All"] + data_asset_data['data_asset_name'].dropna().astype(str).tolist()
    selected_data_asset = st.selectbox(
        "Select Data Asset:",
        options=data_asset_options,
        help="Filter by data asset name"
    )

# Run_ID filter
with col3:
    with st.spinner(f"Loading Run IDs..."):
        run_id_query = f"SELECT DISTINCT dq_run_id FROM `{DQ_RESULTS_VIEW}` ORDER BY dq_run_id DESC LIMIT {ROW_LIMIT}"
        run_id_data = sqlQuery(client, run_id_query)
        run_id_data = lower_columns(run_id_data)
        run_id_options = ["Latest Run", "Latest Run Per Day", "All Runs"] + run_id_data['dq_run_id'].dropna().astype(
            str).tolist()
        default_index = get_list_index(run_id_options, url_run_id) if url_run_id else 0
        run_id_selected = st.selectbox(
            "Select Run_ID:",
            options=run_id_options,
            index=default_index,
            help="Select run_id, Latest Run, or Latest Run Per Day"
        )

# Date range filter
with col4:
    date_query = f"SELECT MIN(run_timestamp) AS min_date, MAX(run_timestamp) AS max_date FROM `{DQ_RESULTS_VIEW}`"
    date_data = sqlQuery(client, date_query)
    date_data = lower_columns(date_data)
    if not date_data.empty and pd.notnull(date_data['min_date'][0]) and pd.notnull(date_data['max_date'][0]):
        min_date = pd.to_datetime(date_data['min_date'][0])
        max_date = pd.to_datetime(date_data['max_date'][0])
    else:
        min_date = max_date = datetime.today()
    date_range = st.date_input(
        "Select Date Range:",
        value=(min_date, max_date),
        min_value=min_date,
        max_value=max_date
    )
    start_date, end_date = date_range
    start_date_str = start_date.strftime("%Y-%m-%d")
    end_date_str = end_date.strftime("%Y-%m-%d")

# --- Build filter ---
filter_sql = build_filter_sql(selected_rule_group, selected_data_asset)
filter_sql = f" AND {filter_sql}" if filter_sql else " AND 1=1"

# --- Load run results ---
with st.spinner(f"Loading data from Run Results Table..."):
    if run_id_selected == "Latest Run":
        query = f"""
            SELECT ranked.test_case_id,ranked.dq_run_id, ranked.run_timestamp, ranked.rule_group, 
                ranked.rule_id, ranked.severity, ranked.rule_result, ranked.anomalies_count,
                ranked.rule_descr, ranked.data_asset_name, ranked.dq_dim, ranked.rule_sql          
            FROM (
                SELECT r.*, rr.rule_group, rr.test_case_id,
                       ROW_NUMBER() OVER (
                           PARTITION BY r.rule_id
                           ORDER BY r.dq_run_id DESC
                       ) AS rn
                FROM `{DQ_RESULTS_VIEW}` r
                LEFT JOIN `{DQ_RULES_VIEW}` rr
                  ON r.rule_id = rr.rule_id
                WHERE 1=1 {filter_sql}
            ) ranked
            WHERE rn = 1
            ORDER BY anomalies_count DESC
            LIMIT {ROW_LIMIT}
        """
    elif run_id_selected == "Latest Run Per Day":
        query = f"""
            SELECT ranked.test_case_id,ranked.dq_run_id, ranked.run_timestamp, ranked.rule_group, 
                ranked.rule_id, ranked.severity, ranked.rule_result, ranked.anomalies_count,
                ranked.rule_descr, ranked.data_asset_name, ranked.dq_dim, ranked.rule_sql
            FROM (
                SELECT r.*, rr.rule_group,rr.test_case_id, 
                       ROW_NUMBER() OVER (
                           PARTITION BY r.rule_id, DATE(r.run_timestamp)
                           ORDER BY r.run_timestamp DESC
                       ) AS rn
                FROM `{DQ_RESULTS_VIEW}` r
                LEFT JOIN `{DQ_RULES_VIEW}` rr
                  ON r.rule_id = rr.rule_id
                WHERE date(r.run_timestamp) BETWEEN DATE '{start_date_str}' AND DATE_ADD(DATE '{end_date_str}', INTERVAL 1 DAY)
                  {filter_sql}
            ) ranked
            WHERE rn = 1
            ORDER BY rule_id, run_timestamp DESC
            LIMIT {ROW_LIMIT}
        """
    elif run_id_selected == "All Runs":
        query = f"""
            SELECT rr.test_case_id,r.dq_run_id, r.run_timestamp, rr.rule_group, 
                r.rule_id, r.severity, r.rule_result, r.anomalies_count,
                r.rule_descr, rr.data_asset_name, r.dq_dim, r.rule_sql
            FROM `{DQ_RESULTS_VIEW}` r
            LEFT JOIN `{DQ_RULES_VIEW}` rr
              ON r.rule_id = rr.rule_id
            WHERE date(run_timestamp) BETWEEN DATE '{start_date_str}' AND DATE_ADD(DATE '{end_date_str}', INTERVAL 1 DAY)
              {filter_sql}
            ORDER BY dq_run_id DESC, anomalies_count DESC
            LIMIT {ROW_LIMIT}
        """
    else:  # run_id_selected: #one selected run
        query = f"""
            SELECT rr.test_case_id,r.dq_run_id, r.run_timestamp, rr.rule_group, 
                r.rule_id, r.severity, r.rule_result, r.anomalies_count,
                r.rule_descr, rr.data_asset_name, r.dq_dim, r.rule_sql
            FROM `{DQ_RESULTS_VIEW}` r
            LEFT JOIN `{DQ_RULES_VIEW}` rr
              ON r.rule_id = rr.rule_id
            WHERE dq_run_id = '{run_id_selected}'
              AND date(run_timestamp) BETWEEN DATE '{start_date_str}' AND DATE_ADD(DATE '{end_date_str}', INTERVAL 1 DAY)
              {filter_sql}
            ORDER BY dq_run_id DESC, anomalies_count DESC
            LIMIT {ROW_LIMIT}
        """

    run_results_data = sqlQuery(client, query)
    run_results_data = lower_columns(run_results_data)

# --- Overall metrics ---
if not run_results_data.empty:
    total_rules = len(run_results_data)
    passed_count = (run_results_data['rule_result'] == 'Passed').sum()
    failed_count = (run_results_data['rule_result'] == 'Failed').sum()
    passed_pct = (passed_count / total_rules * 100) if total_rules > 0 else 0
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Total Rules", f"{total_rules:,}")
    col2.metric("Passed", f"{passed_count:,}")
    col3.metric("Failed", f"{failed_count:,}")
    col4.metric("Passed %", f"{passed_pct:.1f}%")

# --- Tabs for Aggregates, Details, and Historical Analysis ---
tab1, tab2, tab3 = st.tabs(["📊 AGGREGATED RESULTS", "📋 RUN DETAILS", "📈 HISTORICAL ANALYSIS"])

with tab1:  # AGGREGATED RESULTS =========================
    if not run_results_data.empty:
        chart_a = run_results_data.groupby(["dq_dim", "rule_result"])["rule_id"].count().reset_index()
        fig_a = px.bar(chart_a, x="dq_dim", y="rule_id", color="rule_result",
                       color_discrete_map={"Passed": "green", "Failed": "red"},
                       title="Count of Rules by Dimension", barmode="stack", text_auto=True)
        st.plotly_chart(fig_a, use_container_width=True)

        chart_c = run_results_data.groupby(["rule_group", "rule_result"])["rule_id"].count().reset_index()
        fig_c = px.bar(chart_c, y="rule_group", x="rule_id", color="rule_result",
                       color_discrete_map={"Passed": "green", "Failed": "red"},
                       title="Count of Rules by Rule Group", barmode="stack", orientation="h", text_auto=True)
        st.plotly_chart(fig_c, use_container_width=True)

        chart_b = run_results_data.groupby(["data_asset_name", "rule_result"])["rule_id"].count().reset_index()
        fig_b = px.bar(chart_b, y="data_asset_name", x="rule_id", color="rule_result",
                       color_discrete_map={"Passed": "green", "Failed": "red"},
                       title="Count of Rules by Data Asset", barmode="stack", orientation="h", text_auto=True)
        st.plotly_chart(fig_b, use_container_width=True)

with tab2:  # RUN DETAILS =========================
    # run_results table
    # Define a styling function
    def highlight_rule_result(row):
        if row['rule_result'] == 'Failed':
            return ['background-color: #f8d7da'] * len(row)  # light red
        else:
            return ['background-color: #d4edda'] * len(row)  # light green


    # Apply styling
    if not run_results_data.empty:
        styled_df = run_results_data.style.apply(highlight_rule_result, axis=1)

        # Display with styling
        run_results_df = st.dataframe(
            styled_df,
            use_container_width=True,
            key="run_results_data_editor",
            on_select="rerun",
            selection_mode="single-row"
        )

        # get selected row id(s)
        row_ids = run_results_df.selection.rows
        if row_ids:  # not empty
            filtered_df = run_results_data.iloc[row_ids]
            rule_id_value = filtered_df.iloc[0]['rule_id']  # get first row

    # Anomalies ==================================================

    if rule_id_value == 0:
        # a rule not selected yet in Run Results table - nothing to show
        st.write("**Click on the first column to choose a rule for detailed review**")
    else:
        st.subheader("🔍 Anomalies Analysis")
        col1, col2 = st.columns([3, 1])

        # Get available RWI detail tables
        with st.spinner("Loading available tables..."):
            tables_df = getAvailableTables()

        if tables_df.empty:
            st.error("No tables available or error loading tables from catalog")
            st.stop()

        with col1:
            # Create RWI table selection dropdown
            table_options = tables_df['display_name'].tolist()
            # Get the appropriate index
            rule_table_name = f"{PROJECT_ID}.{BQ_DATASET}.dq_rwi_" + str(rule_id_value)
            selected_index = get_list_index(table_options, rule_table_name)
            # Render selectbox
            selected_table = st.selectbox(
                "Choose table:",
                options=table_options,
                index=selected_index,
                help="Select a table from the available tables in your BigQuery dataset",
                key="table_selector"
            )

        with col2:
            # Add limit control
            row_limit = st.number_input(
                "Row limit:",
                min_value=10,
                max_value=10000,
                value=1000,
                step=100,
                help="Maximum number of rows to display"
            )

        if selected_table:
            # Get the full table name
            selected_table_info = tables_df[tables_df['display_name'] == selected_table].iloc[0]
            full_table_name = selected_table_info['full_table_name']

            # Display table information
            st.write(f"**Table statistics**")

            # Get table metadata
            with st.spinner("Loading table information..."):
                table_info = getTableInfo(full_table_name)

            # Display table stats
            col1, col2, col3 = st.columns(3)
            with col1:
                st.metric("Total Rows", f"{table_info['row_count']:,}")
            with col2:
                st.metric("Columns", len(table_info['columns_info']))
            with col3:
                st.metric("Showing", f"{min(row_limit, table_info['row_count']):,}")

            # Load and display table data
            st.subheader("Detailed Anomalies")

            with st.spinner(f"Loading data from {selected_table}..."):
                data = getTableData(full_table_name, row_limit)

            if not data.empty:
                # Add search functionality
                search_term = st.text_input("🔍 Search in data:", placeholder="Enter search term...")

                if search_term:
                    # Filter data based on search term (case-insensitive)
                    filtered_data = data[
                        data.astype(str).apply(
                            lambda x: x.str.contains(search_term, case=False, na=False)
                        ).any(axis=1)
                    ]
                    st.info(f"Found {len(filtered_data):,} rows matching '{search_term}'")
                    display_data = filtered_data
                else:
                    display_data = data

                # Display the data in non-editable grid
                non_editable_data = st.dataframe(
                    display_data,
                    use_container_width=True,
                    height=600,
                    key=f"data_editor_{selected_table}"
                )

                # Export functionality
                col1, col2 = st.columns([1, 3])

                with col1:
                    # Download as CSV
                    csv = display_data.to_csv(index=False)
                    st.download_button(
                        label="📥 Download CSV",
                        data=csv,
                        file_name=f"{selected_table.replace('.', '_')}_data.csv",
                        mime="text/csv"
                    )

                with col2:
                    # Show SQL query
                    if st.button("📝 Show SQL Query"):
                        st.code(f"SELECT * FROM `{full_table_name}` LIMIT {row_limit}", language="sql")

                # Show column information
                with st.expander("📋 Column Information"):
                    if not table_info['columns_info'].empty:
                        st.dataframe(
                            table_info['columns_info'],
                            use_container_width=True,
                            height=200
                        )
                    else:
                        st.write("No column information available")

                # Show basic statistics for numeric columns
                numeric_cols = display_data.select_dtypes(include=['number']).columns
                if len(numeric_cols) > 0:
                    with st.expander("📊 Numeric Column Statistics"):
                        st.dataframe(
                            display_data[numeric_cols].describe(),
                            use_container_width=True
                        )

                # Show data types
                with st.expander("🔧 Data Types"):
                    dtype_df = pd.DataFrame({
                        'Column': display_data.columns,
                        'Data Type': display_data.dtypes.astype(str),
                        'Non-Null Count': display_data.count(),
                        'Null Count': display_data.isnull().sum()
                    })
                    st.dataframe(dtype_df, use_container_width=True)

            else:
                st.warning(f"No data found in table {selected_table}")

with tab3:  # HISTORICAL ANALYSIS =========================
    if run_id_selected != "Latest Run Per Day":
        st.info("Select 'Latest Run Per Day' in Run ID dropdown to see historical data")
    if not run_results_data.empty:
        # Truncate run_timestamp to date for grouping
        run_results_data['run_date'] = pd.to_datetime(run_results_data['run_timestamp']).dt.date
        chart_hist = run_results_data.groupby(["run_date", "rule_result"])["rule_id"].count().reset_index()

        fig_hist = px.bar(
            chart_hist,
            x="run_date",
            y="rule_id",
            color="rule_result",
            color_discrete_map={"Passed": "green", "Failed": "red"},
            title="Count of Rules by Day and Result",
            barmode="stack",
            text_auto=True
        )
        st.plotly_chart(fig_hist, use_container_width=True)
    else:
        st.info("No data available for historical analysis.")

# Add refresh button
if st.button("🔄 Refresh"):
    st.cache_data.clear()
    st.cache_resource.clear()
    st.rerun()

st.markdown("---")
st.write("v.1.1.0")
st.markdown("💡 **Tips:**")
st.markdown("- Click on column headers to sort")
st.markdown("- Use the download button to export data as CSV")
st.markdown("- Adjust the row limit to load more/fewer rows")
