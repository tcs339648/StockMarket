import sqlite3
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Stock of Your Choice", layout="wide")

# 1. CSS to make top metric text smaller and prevent '...' truncation
st.markdown("""
    <style>
    [data-testid="stMetricValue"] {
        font-size: 18px !important;
        white-space: normal !important;
        overflow-wrap: break-word !important;
        line-height: 1.3 !important;
    }
    [data-testid="stMetricLabel"] {
        font-size: 13px !important;
    }
    </style>
    """, unsafe_allow_html=True)

st.title("Indian Stock Fundamentals, Thesis & Policy Tracker")

conn = sqlite3.connect("stocks.db")
stocks_df = pd.read_sql("SELECT * FROM qualified_stocks ORDER BY Ticker", conn)
thesis_df = pd.read_sql("SELECT * FROM thesis", conn)
news_df = pd.read_sql("SELECT * FROM news_impact", conn)
prices_df = pd.read_sql("SELECT * FROM daily_prices", conn)
q_df = pd.read_sql("SELECT * FROM quarterly_results", conn)

# Safely load optional tables (15-day news & FII/DII shareholding)
existing_tables = pd.read_sql("SELECT name FROM sqlite_master WHERE type='table'", conn)["name"].tolist()
auto_news_df = pd.read_sql("SELECT * FROM market_news_15d", conn) if "market_news_15d" in existing_tables else pd.DataFrame()
sh_df = pd.read_sql("SELECT * FROM shareholding", conn) if "shareholding" in existing_tables else pd.DataFrame()
conn.close()

if stocks_df.empty:
    st.warning("No stock data found yet. Run update_data.py first.")
    st.stop()

# Sidebar Filter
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
inst_pct = stock_meta["Institutions_Pct"].iloc[0] if ("Institutions_Pct" in stock_meta.columns and not stock_meta.empty) else None
promoter_pct = stock_meta["Promoter_Pct"].iloc[0] if ("Promoter_Pct" in stock_meta.columns and not stock_meta.empty) else None

stock_q = q_df[q_df["Ticker"] == selected].sort_values("Quarter", ascending=False)
stock_thesis = thesis_df[thesis_df["Ticker"] == selected]
stock_prices = prices_df[prices_df["Ticker"] == selected].sort_values("Date")
stock_news = news_df[news_df["Ticker"] == selected].sort_values("Date", ascending=False)
stock_auto_news = auto_news_df[auto_news_df["Ticker"] == selected].sort_values("Date", ascending=False) if not auto_news_df.empty else pd.DataFrame()

# Calculate TTM & Growth status
ttm_pat = stock_q["PAT_Cr"].head(4).sum() if len(stock_q) >= 4 else None
ttm_sales = stock_q["Sales_Cr"].head(4).sum() if (len(stock_q) >= 4 and stock_q["Sales_Cr"].notna().any()) else None
pe_now = round(mcap / ttm_pat, 2) if (mcap and ttm_pat and ttm_pat > 0) else None

growth_status = "Insufficient Qtrs"
pat_growth_pct = None
if len(stock_q) >= 5:
    prev_ttm_pat = stock_q["PAT_Cr"].iloc[1:5].sum()
    if prev_ttm_pat and prev_ttm_pat > 0:
        pat_growth_pct = round(((ttm_pat - prev_ttm_pat) / prev_ttm_pat) * 100, 1)
    if ttm_sales is not None:
        prev_ttm_sales = stock_q["Sales_Cr"].iloc[1:5].sum()
        growth_status = "Growth" if (ttm_pat > prev_ttm_pat and ttm_sales > prev_ttm_sales) else "No Growth"
    else:
        growth_status = "Growth" if (ttm_pat > prev_ttm_pat) else "No Growth"

# Fair Value calculation
justified_pe = 25.0
if not stock_thesis.empty and pd.notna(stock_thesis["Justified_PE"].iloc[0]):
    justified_pe = float(stock_thesis["Justified_PE"].iloc[0])

fair_price = round(cmp * (justified_pe / pe_now), 2) if (cmp and pe_now and pe_now > 0) else None
gap_pct = round(((fair_price - cmp) / cmp) * 100, 2) if (fair_price and cmp) else None

# Top Metric Strip (No dots / truncation)
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Status", growth_status)
c2.metric("CMP", f"₹{cmp:,.2f}" if cmp else "N/A")
c3.metric("Fair Price", f"₹{fair_price:,.2f}" if fair_price else "N/A", f"{gap_pct}%" if gap_pct is not None else None)
c4.metric("PE Now / Target PE", f"{pe_now}x / {justified_pe}x" if pe_now else "N/A")
c5.metric("Market Cap", f"₹{mcap:,.0f} Cr" if mcap else "N/A")

st.divider()

# 2. Automated Buy Analysis + Personal Thesis
st.subheader("Why Buy This Stock? (Automated Analysis & Personal Thesis)")

analysis_points = []
if gap_pct is not None:
    if gap_pct > 10:
        analysis_points.append(f"**Attractive Valuation:** Trading at **{pe_now}x** PE vs. target **{justified_pe}x** PE, offering a **{gap_pct}%** upside to Fair Price (₹{fair_price:,.2f}).")
    elif gap_pct >= -5:
        analysis_points.append(f"**Fairly Valued:** Trading near its justified valuation (**{pe_now}x** vs. **{justified_pe}x** target PE).")
    else:
        analysis_points.append(f"**Expensive Valuation:** Trading at a premium (**{pe_now}x** vs. **{justified_pe}x** target PE); wait for earnings catch-up or a dip.")

if pat_growth_pct is not None:
    trend_word = "expanding" if pat_growth_pct > 0 else "contracting"
    analysis_points.append(f"**Earnings Momentum:** TTM Net Profit (PAT) is {trend_word} by **{pat_growth_pct:+.1f}%** compared to the prior 4-quarter period.")

if not stock_prices.empty and cmp:
    high_52w = stock_prices["Close"].max()
    low_52w = stock_prices["Close"].min()
    off_high = round(((cmp - high_52w) / high_52w) * 100, 1)
    analysis_points.append(f"**Price Action:** Currently **{abs(off_high)}%** {'below' if off_high < 0 else 'at'} its 1-year high of ₹{high_52w:,.2f} (1Y Low: ₹{low_52w:,.2f}).")

if analysis_points:
    st.markdown("\n".join([f"- {pt}" for pt in analysis_points]))

if not stock_thesis.empty:
    row = stock_thesis.iloc[0]
    st.success(f"**My Personal Thesis:** {row.get('Reason_To_Buy', '')}")
    st.caption(f"Added On: {row.get('Date_Added', 'N/A')} | Entry Price: ₹{row.get('Entry_Price', 'N/A')} | Key Risk: {row.get('Key_Risk', 'N/A')}")
else:
    st.info("No personal buying thesis logged yet. Add it in your Google Sheet 'Thesis' tab.")

st.divider()

# 3. FIIs & DIIs / Institutional Investment Section
st.subheader("FIIs & DIIs / Institutional Shareholding")
sh_stock = sh_df[sh_df["Ticker"] == selected].sort_values("Quarter") if not sh_df.empty else pd.DataFrame()

if len(sh_stock) >= 2:
    # Detailed 6-Month FII & DII comparison from Google Sheet 'Shareholding' tab
    recent_sh = sh_stock.tail(3)
    latest = recent_sh.iloc[-1]
    six_mo = recent_sh.iloc[0]
    fii_chg = round(latest["FII_Pct"] - six_mo["FII_Pct"], 2)
    dii_chg = round(latest["DII_Pct"] - six_mo["DII_Pct"], 2)

    ic1, ic2, ic3 = st.columns(3)
    ic1.metric("FII Holding (6M Change)", f"{latest['FII_Pct']:.2f}%", f"{fii_chg:+.2f}%")
    ic2.metric("DII Holding (6M Change)", f"{latest['DII_Pct']:.2f}%", f"{dii_chg:+.2f}%")
    ic3.metric("Total Institutional", f"{(latest['FII_Pct'] + latest['DII_Pct']):.2f}%", f"{(fii_chg + dii_chg):+.2f}%")
    st.dataframe(recent_sh[["Quarter", "FII_Pct", "DII_Pct"]], hide_index=True, use_container_width=True)
else:
    # Fallback to yfinance Institutional & Promoter snapshot
    ic1, ic2 = st.columns(2)
    ic1.metric("Institutional Holding (FII + DII Combined)", f"{inst_pct:.2f}%" if pd.notna(inst_pct) else "N/A")
    ic2.metric("Promoter / Insider Holding", f"{promoter_pct:.2f}%" if pd.notna(promoter_pct) else "N/A")
    st.caption("Tip: Free Yahoo Finance data shows combined current institutional holding. To track exact 6-month FII vs. DII changes, add a 'Shareholding' tab (Ticker, Quarter, FII_Pct, DII_Pct) to your Google Sheet.")

st.divider()

# 4. Two-Column Middle Section: Quarterly Results (Auto-removing empty Sales/EBITDA) + Price Trend
left_col, right_col = st.columns(2)
with left_col:
    st.subheader("Quarterly Fundamentals (₹ Cr)")
    if not stock_q.empty:
        display_q = stock_q[["Quarter", "Sales_Cr", "EBITDA_Cr", "PAT_Cr"]].copy()
        # Remove Sales_Cr and EBITDA_Cr if all rows are None/NaN
        display_q = display_q.dropna(axis=1, how="all")
        st.dataframe(display_q, hide_index=True, use_container_width=True)
    else:
        st.write("No quarterly data available.")

with right_col:
    st.subheader("Close Price Trend (1 Year)")
    if not stock_prices.empty:
        st.line_chart(stock_prices.set_index("Date")["Close"])

st.divider()

# 5. Market News (Last 15 Days) & Manual Policy Tracker
st.subheader("Market News (Last 15 Days — Good vs. Bad)")
if not stock_auto_news.empty:
    st.dataframe(
        stock_auto_news[["Date", "Sentiment", "Headline", "Source", "Link"]],
        column_config={"Link": st.column_config.LinkColumn("Article")},
        hide_index=True,
        use_container_width=True
    )
else:
    st.write("No recent market news fetched in the last 15 days for this stock.")

st.subheader("Tracked Policy & Thesis Notes (From Google Sheet)")
if not stock_news.empty:
    st.dataframe(stock_news[["Date", "Sentiment", "Headline", "Impact_Note"]], hide_index=True, use_container_width=True)
else:
    st.write("No manual policy impacts logged for this stock yet.")
