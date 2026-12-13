import sqlite3
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Vivekam-Style Indian Stock Tracker", layout="wide")
st.title("Indian Stock Fundamentals, Thesis & Policy Tracker")

conn = sqlite3.connect("stocks.db")
stocks_df = pd.read_sql("SELECT * FROM qualified_stocks ORDER BY Ticker", conn)
thesis_df = pd.read_sql("SELECT * FROM thesis", conn)
news_df = pd.read_sql("SELECT * FROM news_impact", conn)
prices_df = pd.read_sql("SELECT * FROM daily_prices", conn)
q_df = pd.read_sql("SELECT * FROM quarterly_results", conn)
conn.close()

if stocks_df.empty:
    st.warning("No stock data found yet. Run update_data.py first.")
    st.stop()

# Filter toggle: Only curated picks with Thesis notes OR all >5000 Cr stocks
view_mode = st.sidebar.radio(
    "Stock Universe",
    ["My Tracked Picks (With Thesis)", "All Stocks (> ₹5,000 Cr)"]
)

if view_mode == "My Tracked Picks (With Thesis)" and not thesis_df.empty:
    available_tickers = sorted(thesis_df["Ticker"].dropna().unique().tolist())
else:
    available_tickers = stocks_df["Ticker"].tolist()

selected = st.sidebar.selectbox("Select Stock", available_tickers)

# Pull stock details
stock_meta = stocks_df[stocks_df["Ticker"] == selected]
cmp = float(stock_meta["CMP"].iloc[0]) if not stock_meta.empty else None
mcap = float(stock_meta["Market_Cap_Cr"].iloc[0]) if not stock_meta.empty else None

stock_q = q_df[q_df["Ticker"] == selected].sort_values("Quarter", ascending=False)
stock_thesis = thesis_df[thesis_df["Ticker"] == selected]
stock_prices = prices_df[prices_df["Ticker"] == selected].sort_values("Date")
stock_news = news_df[news_df["Ticker"] == selected].sort_values("Date", ascending=False)

# Calculate TTM & Growth status from latest 4 quarters vs prior quarters
ttm_pat = stock_q["PAT_Cr"].head(4).sum() if len(stock_q) >= 4 else None
ttm_sales = stock_q["Sales_Cr"].head(4).sum() if len(stock_q) >= 4 else None
pe_now = round(mcap / ttm_pat, 2) if (mcap and ttm_pat and ttm_pat > 0) else None

growth_status = "Insufficient Qtrs"
if len(stock_q) >= 5:
    prev_ttm_pat = stock_q["PAT_Cr"].iloc[1:5].sum()
    prev_ttm_sales = stock_q["Sales_Cr"].iloc[1:5].sum()
    if ttm_pat > prev_ttm_pat and ttm_sales > prev_ttm_sales:
        growth_status = "Growth"
    else:
        growth_status = "No Growth"

# Fair Value calculation using Justified PE from Thesis (or default 25x)
justified_pe = 25.0
if not stock_thesis.empty and pd.notna(stock_thesis["Justified_PE"].iloc[0]):
    justified_pe = float(stock_thesis["Justified_PE"].iloc[0])

fair_price = round(cmp * (justified_pe / pe_now), 2) if (cmp and pe_now and pe_now > 0) else None
gap_pct = round(((fair_price - cmp) / cmp) * 100, 2) if (fair_price and cmp) else None

# Top Metric Strip (Vivekam Left Card Summary)
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Status", growth_status)
c2.metric("CMP", f"₹{cmp:,.2f}" if cmp else "N/A")
c3.metric("Fair Price", f"₹{fair_price:,.2f}" if fair_price else "N/A", f"{gap_pct}%" if gap_pct is not None else None)
c4.metric("PE Now / Target PE", f"{pe_now}x / {justified_pe}x" if pe_now else "N/A")
c5.metric("Market Cap", f"₹{mcap:,.0f} Cr" if mcap else "N/A")

# Reason for Buying Section
st.subheader("Why I Bought This Stock (Investment Thesis)")
if not stock_thesis.empty:
    row = stock_thesis.iloc[0]
    st.success(f"**Reason to Buy:** {row.get('Reason_To_Buy', '')}")
    st.caption(f"Added On: {row.get('Date_Added', 'N/A')} | Entry Price: ₹{row.get('Entry_Price', 'N/A')} | Key Risk: {row.get('Key_Risk', 'N/A')}")
else:
    st.info("No personal buying thesis logged for this stock yet. Add it in your Google Sheet 'Thesis' tab.")

# Two-Column Middle Section: Quarterly Results + Price Trend
left_col, right_col = st.columns(2)
with left_col:
    st.subheader("Quarterly Fundamentals (₹ Cr)")
    if not stock_q.empty:
        st.dataframe(stock_q[["Quarter", "Sales_Cr", "EBITDA_Cr", "PAT_Cr"]], use_container_width=True)
    else:
        st.write("No quarterly data available.")

with right_col:
    st.subheader("Close Price Trend (1 Year)")
    if not stock_prices.empty:
        st.line_chart(stock_prices.set_index("Date")["Close"])

# Bottom Section: Latest News & Policy Impact
st.subheader("Latest News & Policy Impact (Since Tracking)")
if not stock_news.empty:
    st.dataframe(stock_news[["Date", "Sentiment", "Headline", "Impact_Note"]], use_container_width=True)
else:
    st.write("No news or policy impacts logged for this stock yet.")