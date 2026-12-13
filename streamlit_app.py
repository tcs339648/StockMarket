import sqlite3
import numpy as np
import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="ArthaPulse — Single-Stock Research Cockpit",
    layout="wide",
)

DB_PATH = "stocks.db"


def clean_columns(df: pd.DataFrame) -> pd.DataFrame:
    if df is not None and not df.empty:
        df.columns = [str(c).replace("\ufeff", "").strip() for c in df.columns]
    return df


def infer_stock_type(row: pd.Series) -> str:
    manual = str(row.get("Stock_Type") or "").strip()
    if manual and manual.lower() not in ["nan", "none", "unclassified", ""]:
        return manual

    auto_col = str(row.get("Auto_Stock_Type") or "").strip()
    if auto_col and auto_col.lower() not in ["nan", "none", "unclassified", ""]:
        return auto_col

    text = f"{row.get('Sector', '')} {row.get('Industry', '')}".lower()
    futuristic_kw = [
        "semiconductor", "solar", "renewable", "clean energy", "biotech", "genomic",
        "aerospace", "defense", "electronic", "software", "it services", "cloud",
        "electric", "ev ", "battery", "automation", "robotics", "medical device",
        "specialty chemical", "telecommunication", "internet", "fintech", "data"
    ]
    cyclical_kw = [
        "steel", "aluminum", "copper", "mining", "metal", "oil", "gas", "coal",
        "cement", "construction", "infrastructure", "auto", "shipping", "marine",
        "airline", "hotel", "resort", "real estate", "fertilizer", "paper", "sugar",
        "textile", "commodit", "basic materials", "energy"
    ]
    if any(k in text for k in futuristic_kw):
        return "Futuristic"
    if any(k in text for k in cyclical_kw):
        return "Cyclical"
    if (row.get("TTM_PAT_Growth_Pct") or 0) >= 25.0:
        return "Current Trending"
    return "Core Compounder"


@st.cache_data(ttl=300)
def load_data(db_path: str):
    conn = sqlite3.connect(db_path)
    try:
        stocks_df = pd.read_sql("SELECT * FROM qualified_stocks ORDER BY MarketCap_Cr DESC", conn)
    except Exception:
        stocks_df = pd.DataFrame()

    try:
        thesis_df = pd.read_sql("SELECT * FROM thesis", conn)
    except Exception:
        thesis_df = pd.DataFrame()

    try:
        news_df = pd.read_sql("SELECT * FROM news_impact", conn)
    except Exception:
        news_df = pd.DataFrame()

    try:
        prices_df = pd.read_sql("SELECT * FROM daily_prices", conn)
    except Exception:
        prices_df = pd.DataFrame()

    try:
        q_df = pd.read_sql("SELECT * FROM quarterly_results", conn)
    except Exception:
        q_df = pd.DataFrame()

    conn.close()

    stocks_df = clean_columns(stocks_df)
    thesis_df = clean_columns(thesis_df)
    news_df = clean_columns(news_df)
    prices_df = clean_columns(prices_df)
    q_df = clean_columns(q_df)

    defaults = {
        "Sector": "Other",
        "Industry": "General",
        "Auto_Stock_Type": "",
        "Price": 0.0,
        "MarketCap_Cr": 0.0,
        "Trailing_PE": 0.0,
        "Sectoral_PE": 25.0,
        "EPS": 0.0,
        "ROE_Pct": 0.0,
        "Total_Debt_Cr": np.nan,
        "Net_Debt_Cr": np.nan,
        "Debt_To_Equity": 0.0,
        "OPM_Pct": 0.0,
        "TTM_PAT_Growth_Pct": 0.0,
        "Latest_Q_Date": "",
        "Latest_Q_Sales_Cr": 0.0,
        "Latest_Q_PAT_Cr": 0.0,
        "High_52W": 0.0,
        "Low_52W": 0.0,
        "ArthaPulse_FV": 0.0,
        "Buffett_IV": 0.0,
        "Graham_IV": 0.0,
        "Lynch_IV": 0.0,
        "Expected_3Y_CAGR_Pct": 0.0,
    }
    for col, val in defaults.items():
        if col not in stocks_df.columns:
            stocks_df[col] = val

    if not stocks_df.empty and "Ticker" in stocks_df.columns:
        stocks_df["Ticker"] = stocks_df["Ticker"].astype(str).str.strip().str.upper()

    if not thesis_df.empty and "Ticker" in thesis_df.columns:
        thesis_df["Ticker"] = thesis_df["Ticker"].astype(str).str.strip().str.upper()

    if not news_df.empty and "Ticker" in news_df.columns:
        news_df["Ticker"] = news_df["Ticker"].astype(str).str.strip().str.upper()

    if not stocks_df.empty:
        if not thesis_df.empty and "Ticker" in thesis_df.columns:
            t_sub = thesis_df.drop_duplicates(subset=["Ticker"], keep="last").copy()
            for num_col in ["Entry_Price", "Justified_PE", "Promoter_Pledge_Pct"]:
                if num_col in t_sub.columns:
                    t_sub[num_col] = pd.to_numeric(t_sub[num_col], errors="coerce")
            merged = pd.merge(stocks_df, t_sub, on="Ticker", how="left")
        else:
            merged = stocks_df.copy()

        for t_col in [
            "Entry_Price",
            "Justified_PE",
            "Promoter_Pledge_Pct",
            "Reason_To_Buy",
            "Key_Risk",
            "Stock_Type",
            "Disruption_And_Projects",
            "Interest_Rate_Risk",
            "Fuel_Input_Risk",
            "Govt_Policy_Risk",
        ]:
            if t_col not in merged.columns:
                merged[t_col] = np.nan if t_col in ["Entry_Price", "Justified_PE", "Promoter_Pledge_Pct"] else ""

        merged["Final_Stock_Type"] = merged.apply(infer_stock_type, axis=1)

        target_pe = np.where(
            pd.notna(merged["Justified_PE"]) & (merged["Justified_PE"] > 0),
            merged["Justified_PE"],
            np.where(merged["Sectoral_PE"] > 0, merged["Sectoral_PE"], 25.0),
        )
        merged["Target_PE"] = np.round(target_pe, 2)

        # ArthaPulse Fair Value (uses Justified_PE override if provided, else Sectoral Median P/E)
        merged["ArthaPulse_FV"] = np.where(
            (merged["EPS"] > 0) & (merged["Target_PE"] > 0),
            np.round(merged["EPS"] * merged["Target_PE"], 2),
            0.0,
        )

        for iv_col, out_col in [
            ("ArthaPulse_FV", "Upside_ArthaPulse_Pct"),
            ("Buffett_IV", "Upside_Buffett_Pct"),
            ("Graham_IV", "Upside_Graham_Pct"),
            ("Lynch_IV", "Upside_Lynch_Pct"),
        ]:
            merged[out_col] = np.where(
                (merged["Price"] > 0) & (merged[iv_col] > 0),
                np.round(((merged[iv_col] - merged["Price"]) / merged["Price"]) * 100, 2),
                np.nan,
            )

        def compute_3yr_cagr(r):
            pe_now = r["Trailing_PE"]
            pe_tgt = r["Target_PE"]
            if pe_now <= 0 or pe_tgt <= 0:
                return r.get("Expected_3Y_CAGR_Pct", 0.0)
            g = max(0.05, min((r.get("TTM_PAT_Growth_Pct", 0.0) or 0.0) / 100.0, 0.25))
            pe_adj = (pe_tgt / pe_now) ** (1 / 3)
            return round((((1 + g) * pe_adj) - 1) * 100, 2)

        merged["Expected_3Y_CAGR_Pct"] = merged.apply(compute_3yr_cagr, axis=1)
    else:
        merged = pd.DataFrame()

    return merged, thesis_df, news_df, prices_df, q_df


st.title("⚡ ArthaPulse — Indian Stock Research Cockpit")
st.caption("Select a single stock to view Fundamentals, Debt & Promoter Pledging, Intrinsic Valuations, Charts & Thesis Notes")

df_all, thesis_df, news_df, prices_df, q_df = load_data(DB_PATH)

if df_all.empty:
    st.warning("`qualified_stocks` in `stocks.db` is empty or missing. Run `python update_data.py` first.")
    st.stop()

# ---------------- SIDEBAR FILTERS ----------------
st.sidebar.header("Stock Selector & Filters")

view_mode = st.sidebar.radio(
    "Stock Pool",
    ["All Qualified (> ₹5,000 Cr)", "My Tracked Picks (With Thesis)"],
    index=0,
)

if view_mode == "My Tracked Picks (With Thesis)":
    if not thesis_df.empty and "Ticker" in thesis_df.columns:
        tracked_tickers = set(thesis_df["Ticker"].dropna().unique().tolist())
        pool_df = df_all[df_all["Ticker"].isin(tracked_tickers)].copy()
    else:
        pool_df = df_all.iloc[0:0].copy()
else:
    pool_df = df_all.copy()

sectors = sorted(pool_df["Sector"].dropna().unique().tolist()) if not pool_df.empty else []
selected_sectors = st.sidebar.multiselect("Filter by Sector", options=sectors, default=[])

stock_types = sorted(pool_df["Final_Stock_Type"].dropna().unique().tolist()) if not pool_df.empty else []
selected_types = st.sidebar.multiselect("Filter by Stock Type", options=stock_types, default=[])

enable_25_filter = st.sidebar.checkbox("Only show stocks with > 25% Fair Value Upside", value=False)
upside_basis_map = {
    "ArthaPulse Fair Value (Sector-Median)": ("ArthaPulse_FV", "Upside_ArthaPulse_Pct"),
    "Warren Buffett Intrinsic Value": ("Buffett_IV", "Upside_Buffett_Pct"),
    "Benjamin Graham Intrinsic Value": ("Graham_IV", "Upside_Graham_Pct"),
    "Peter Lynch Intrinsic Value": ("Lynch_IV", "Upside_Lynch_Pct"),
}
selected_basis_label = st.sidebar.selectbox("Fair Value Anchor", options=list(upside_basis_map.keys()), index=0)
fv_col, upside_col = upside_basis_map[selected_basis_label]

filtered_df = pool_df.copy()
if selected_sectors:
    filtered_df = filtered_df[filtered_df["Sector"].isin(selected_sectors)]
if selected_types:
    filtered_df = filtered_df[filtered_df["Final_Stock_Type"].isin(selected_types)]
if enable_25_filter:
    filtered_df = filtered_df[filtered_df[upside_col].fillna(-999) > 25.0]

tab_single, tab_screener = st.tabs(["🎯 Single-Stock Deep-Dive (Primary View)", f"📋 Full Screener Table ({len(filtered_df)})"])

# ==============================================================================
# TAB 1: SINGLE-STOCK DEEP-DIVE (DEFAULT PRIMARY VIEW)
# ==============================================================================
with tab_single:
    if filtered_df.empty:
        st.info("No stocks match your active sidebar filters. Clear a filter on the left to select a stock.")
    else:
        options_df = filtered_df.sort_values("Ticker").copy()
        label_to_ticker = {
            f"{r['Ticker']} — {r['Company']} ({r['Sector']} | {r['Final_Stock_Type']})": r["Ticker"]
            for _, r in options_df.iterrows()
        }
        selected_label = st.selectbox(
            "Choose a Single Stock (type ticker or company name to search):",
            options=list(label_to_ticker.keys()),
            index=0,
        )
        selected_ticker = label_to_ticker[selected_label]
        row = filtered_df[filtered_df["Ticker"] == selected_ticker].iloc[0]

        st.markdown(f"## {row['Company']} (`{selected_ticker}`)")
        st.markdown(
            f"**Sector:** `{row['Sector']}` &nbsp;|&nbsp; "
            f"**Industry:** `{row['Industry']}` &nbsp;|&nbsp; "
            f"**Classification:** `{row['Final_Stock_Type']}`"
        )

        # Row 1: Core Valuation & Growth Metrics
        m1, m2, m3, m4, m5, m6 = st.columns(6)
        m1.metric("Current Price", f"₹{row['Price']:,.2f}")
        m2.metric("Market Cap", f"₹{row['MarketCap_Cr']:,.0f} Cr")
        m3.metric("P/E vs Sector P/E", f"{row['Trailing_PE']:.2f}x", f"Sector: {row['Sectoral_PE']:.2f}x")
        m4.metric("Expected 3-Yr CAGR", f"{row['Expected_3Y_CAGR_Pct']:.1f}%", f"Target P/E: {row['Target_PE']:.2f}x")
        m5.metric("ROE / OPM", f"{row['ROE_Pct']:.1f}%", f"OPM: {row['OPM_Pct']:.1f}%")
        m6.metric("TTM PAT Growth", f"{row['TTM_PAT_Growth_Pct']:+.1f}%")

        # Row 2: Balance Sheet Debt & Promoter Pledging
        st.markdown("### Balance Sheet Debt & Promoter Pledging")
        d1, d2, d3, d4 = st.columns(4)

        tot_debt = row.get("Total_Debt_Cr")
        net_debt = row.get("Net_Debt_Cr")
        de_val = row.get("Debt_To_Equity") or 0.0
        pledge_val = row.get("Promoter_Pledge_Pct")

        if pd.notna(tot_debt):
            debt_status = "Debt-Free / Negligible" if tot_debt < 1 else f"₹{tot_debt:,.2f} Cr"
            d1.metric("Total Debt", debt_status)
        else:
            d1.metric("Total Debt", "Run update_data.py", f"D/E: {de_val:.2f}")

        if pd.notna(net_debt):
            net_label = "Net Cash Surplus" if net_debt < 0 else "Net Debt"
            d2.metric(net_label, f"₹{abs(net_debt):,.2f} Cr")
        else:
            d2.metric("Net Debt", "N/A")

        d3.metric("Debt-to-Equity (D/E)", f"{de_val:.2f}")

        if pd.notna(pledge_val):
            pledge_flag = "High Pledge Risk" if pledge_val > 10 else ("Low Pledge" if pledge_val > 0 else "Zero Pledge")
            d4.metric("Promoter Pledging %", f"{pledge_val:.2f}%", pledge_flag)
        else:
            d4.metric("Promoter Pledging %", "Not Entered", "Add in Thesis Col L")

        # Row 3: 4 Intrinsic Value Models
        st.markdown("### Intrinsic Value & Fair Value Benchmarks")
        iv1, iv2, iv3, iv4 = st.columns(4)
        iv1.metric(
            "ArthaPulse Fair Value",
            f"₹{row['ArthaPulse_FV']:,.2f}",
            f"{row['Upside_ArthaPulse_Pct']:+.1f}%" if pd.notna(row["Upside_ArthaPulse_Pct"]) else "N/A",
        )
        iv2.metric(
            "Warren Buffett (10Y DCF)",
            f"₹{row['Buffett_IV']:,.2f}",
            f"{row['Upside_Buffett_Pct']:+.1f}%" if pd.notna(row["Upside_Buffett_Pct"]) else "N/A",
        )
        iv3.metric(
            "Benjamin Graham IV",
            f"₹{row['Graham_IV']:,.2f}",
            f"{row['Upside_Graham_Pct']:+.1f}%" if pd.notna(row["Upside_Graham_Pct"]) else "N/A",
        )
        iv4.metric(
            "Peter Lynch (PEG=1.0)",
            f"₹{row['Lynch_IV']:,.2f}",
            f"{row['Upside_Lynch_Pct']:+.1f}%" if pd.notna(row["Upside_Lynch_Pct"]) else "N/A",
        )

        # Row 4: Graphs (1-Year Price Chart + Quarterly Sales & PAT Chart)
        st.markdown("### Visual Charts: 1-Year Price Action & Quarterly Performance")
        chart_col1, chart_col2 = st.columns(2)

        with chart_col1:
            st.markdown("**1-Year Daily Price Trend (₹)**")
            p_stock = prices_df[prices_df["Ticker"] == selected_ticker].copy() if (not prices_df.empty and "Ticker" in prices_df.columns) else pd.DataFrame()
            if not p_stock.empty and {"Date", "Close"}.issubset(p_stock.columns):
                p_stock = p_stock.sort_values("Date")
                st.line_chart(p_stock.set_index("Date")["Close"], width="stretch")
            else:
                st.info("No daily price history found for this stock.")

        with chart_col2:
            st.markdown("**Quarterly Sales vs. PAT (₹ Cr)**")
            q_stock = q_df[q_df["Ticker"] == selected_ticker].copy() if (not q_df.empty and "Ticker" in q_df.columns) else pd.DataFrame()
            if not q_stock.empty and "Quarter" in q_stock.columns:
                q_chart = q_stock.sort_values("Quarter").set_index("Quarter")
                plot_cols = [c for c in ["Sales_Cr", "PAT_Cr"] if c in q_chart.columns]
                if plot_cols:
                    st.bar_chart(q_chart[plot_cols], width="stretch")
            else:
                st.info("No quarterly data found for this stock.")

        # Row 5: Automated Valuation & Momentum Summary
        high_52 = row["High_52W"] if row["High_52W"] > 0 else row["Price"]
        low_52 = row["Low_52W"] if row["Low_52W"] > 0 else row["Price"]
        pct_below_high = ((high_52 - row["Price"]) / high_52 * 100) if high_52 > 0 else 0.0

        val_note = (
            f"Trading at a discount ({row[upside_col]:+.1f}% upside) vs. {selected_basis_label} (₹{row[fv_col]:,.2f})."
            if pd.notna(row[upside_col]) and row[upside_col] >= 0
            else f"Trading at a premium ({row[upside_col]:+.1f}% vs. {selected_basis_label} of ₹{row[fv_col]:,.2f}); wait for earnings catch-up or a dip."
            if pd.notna(row[upside_col])
            else "Valuation multiple unavailable."
        )

        st.markdown("### Why Buy This Stock? (Automated Analysis & Personal Thesis)")
        st.markdown(
            f"- **Valuation vs. Sector & Fair Value:** {val_note} (`{row['Trailing_PE']:.2f}x` vs. Sector P/E `{row['Sectoral_PE']:.2f}x`)\n"
            f"- **Earnings Momentum:** TTM Net Profit (PAT) is changing by `{row['TTM_PAT_Growth_Pct']:+.1f}%` vs. prior period; Expected 3-Yr CAGR is `{row['Expected_3Y_CAGR_Pct']:+.1f}%`.\n"
            f"- **Price Action:** Currently `{pct_below_high:.1f}%` below 52W High of `₹{high_52:,.2f}` (52W Low: `₹{low_52:,.2f}`)."
        )

        # Row 6: Thesis, Disruption & Macro Risks
        c_left, c_right = st.columns(2)
        with c_left:
            reason_txt = str(row.get("Reason_To_Buy") or "").strip()
            disruption_txt = str(row.get("Disruption_And_Projects") or "").strip()
            st.write("**Personal Reason to Buy:**", reason_txt if reason_txt and reason_txt != "nan" else "— Add in `Thesis` sheet —")
            st.write("**Sector Disruption / Key Projects:**", disruption_txt if disruption_txt and disruption_txt != "nan" else "— Add in `Thesis` sheet —")

        with c_right:
            ir_risk = str(row.get("Interest_Rate_Risk") or "").strip()
            fuel_risk = str(row.get("Fuel_Input_Risk") or "").strip()
            pol_risk = str(row.get("Govt_Policy_Risk") or "").strip()
            gen_risk = str(row.get("Key_Risk") or "").strip()
            st.write("**Interest Rate Sensitivity:**", ir_risk if ir_risk and ir_risk != "nan" else "—")
            st.write("**Petrol / Crude / Input Rate Sensitivity:**", fuel_risk if fuel_risk and fuel_risk != "nan" else "—")
            st.write("**Govt Policy Risk:**", pol_risk if pol_risk and pol_risk != "nan" else "—")
            st.write("**Other Key Risks:**", gen_risk if gen_risk and gen_risk != "nan" else "—")

        # Row 7: Latest Single Quarter + Full Quarterly Table
        st.markdown("### Quarterly Sales & PAT Breakdown")
        q1, q2, q3 = st.columns(3)
        q1.metric("Latest Quarter End", str(row["Latest_Q_Date"]) if row["Latest_Q_Date"] else "N/A")
        q2.metric("Latest Single-Quarter Sales", f"₹{row['Latest_Q_Sales_Cr']:,.2f} Cr")
        q3.metric("Latest Single-Quarter PAT", f"₹{row['Latest_Q_PAT_Cr']:,.2f} Cr")

        if not q_stock.empty:
            q_cols = [c for c in ["Quarter", "Sales_Cr", "PAT_Cr"] if c in q_stock.columns]
            st.dataframe(
                q_stock[q_cols].sort_values("Quarter", ascending=False),
                width="stretch",
                hide_index=True,
                column_config={
                    "Sales_Cr": st.column_config.NumberColumn("Sales (₹ Cr)", format="₹%.2f"),
                    "PAT_Cr": st.column_config.NumberColumn("PAT (₹ Cr)", format="₹%.2f"),
                },
            )

        # Row 8: News & Policy Impact
        if not news_df.empty and "Ticker" in news_df.columns:
            n_stock = news_df[news_df["Ticker"] == selected_ticker].copy()
            if not n_stock.empty:
                st.markdown("### News & Policy Impact Log")
                st.dataframe(n_stock, width="stretch", hide_index=True)

# ==============================================================================
# TAB 2: FULL SCREENER TABLE (OPTIONAL SECONDARY VIEW)
# ==============================================================================
with tab_screener:
    st.subheader(f"Complete Filtered List ({len(filtered_df)} stocks)")
    screener_cols = [
        "Ticker", "Company", "Sector", "Final_Stock_Type", "Price", "MarketCap_Cr",
        "Total_Debt_Cr", "Debt_To_Equity", "Promoter_Pledge_Pct",
        "Trailing_PE", "Sectoral_PE", "ArthaPulse_FV", upside_col,
        "Expected_3Y_CAGR_Pct", "Buffett_IV", "Graham_IV", "Lynch_IV",
    ]
    existing_cols = [c for c in screener_cols if c in filtered_df.columns]
    disp = filtered_df[existing_cols].sort_values(
        by=upside_col if enable_25_filter else "MarketCap_Cr",
        ascending=False,
        na_position="last",
    )
    dynamic_height = min(9000, max(140, (len(disp) + 1) * 35 + 16))
    st.dataframe(disp, width="stretch", height=dynamic_height, hide_index=True)