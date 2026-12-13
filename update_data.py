import sqlite3
import time
import numpy as np
import pandas as pd
import yfinance as yf

THESIS_URL = "https://docs.google.com/spreadsheets/d/e/2PACX-1vRO2RXtHi9zrVmRsegL7ldOnBXFUqxNNdiCg-9githWinLRvVaziXgbJJuZ6YHcJO1gGD3qcUXUiagD/pub?gid=0&single=true&output=csv"
NEWS_URL = "https://docs.google.com/spreadsheets/d/e/2PACX-1vRO2RXtHi9zrVmRsegL7ldOnBXFUqxNNdiCg-9githWinLRvVaziXgbJJuZ6YHcJO1gGD3qcUXUiagD/pub?gid=1563989578&single=true&output=csv"

MIN_MCAP_CR = 5000
INDIA_AAA_YIELD = 7.1
DISCOUNT_RATE = 0.11


def auto_classify_stock(sector: str, industry: str, pat_growth: float, price: float, high_52w: float) -> str:
    text = f"{sector} {industry}".lower()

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
    if pat_growth >= 25.0 or (high_52w > 0 and price >= 0.92 * high_52w):
        return "Current Trending"
    return "Core Compounder"


def calc_intrinsic_values(eps: float, fcf_per_share: float, growth_pct: float):
    g_capped = max(5.0, min(growth_pct, 22.0))
    g_dec = g_capped / 100.0

    graham_iv = (eps * (8.5 + 2 * g_capped) * 4.4) / INDIA_AAA_YIELD if eps > 0 else 0.0
    lynch_iv = eps * g_capped if eps > 0 else 0.0

    base_cf = fcf_per_share if fcf_per_share > 0 else (eps * 0.80 if eps > 0 else 0.0)
    buffett_iv = 0.0
    if base_cf > 0:
        pv_10yr = sum((base_cf * ((1 + g_dec) ** t)) / ((1 + DISCOUNT_RATE) ** t) for t in range(1, 11))
        cf_10 = base_cf * ((1 + g_dec) ** 10)
        terminal_val = (cf_10 * 1.04) / (DISCOUNT_RATE - 0.04)
        pv_terminal = terminal_val / ((1 + DISCOUNT_RATE) ** 10)
        buffett_iv = pv_10yr + pv_terminal

    return round(buffett_iv, 2), round(graham_iv, 2), round(lynch_iv, 2)


def main():
    conn = sqlite3.connect("stocks.db")

    thesis_df = pd.read_csv(THESIS_URL)
    news_df = pd.read_csv(NEWS_URL)
    thesis_df.columns = [str(c).replace("\ufeff", "").strip() for c in thesis_df.columns]
    news_df.columns = [str(c).replace("\ufeff", "").strip() for c in news_df.columns]
    thesis_df.to_sql("thesis", conn, if_exists="replace", index=False)
    news_df.to_sql("news_impact", conn, if_exists="replace", index=False)

    universe_df = pd.read_csv("universe.csv")
    if "Series" in universe_df.columns:
        universe_df = universe_df[universe_df["Series"].isin(["EQ", "BE"])]
    symbols = universe_df["Symbol"].dropna().astype(str).str.strip().unique().tolist()

    qualified_stocks = []
    all_prices = []
    all_quarters = []

    print(f"Scanning {len(symbols)} NSE symbols for ArthaPulse DB...")

    for sym in symbols:
        yf_sym = f"{sym}.NS"
        try:
            ticker = yf.Ticker(yf_sym)
            info = ticker.info or {}
            mcap = info.get("marketCap", 0) or 0
            mcap_cr = mcap / 1e7

            if mcap_cr < MIN_MCAP_CR:
                continue

            price = info.get("currentPrice") or info.get("regularMarketPrice") or 0
            pe = info.get("trailingPE") or 0
            eps = info.get("trailingEps") or (price / pe if pe > 0 else 0)
            roe = (info.get("returnOnEquity") or 0) * 100
            de_ratio = info.get("debtToEquity") or 0
            total_debt_cr = (info.get("totalDebt") or 0) / 1e7
            total_cash_cr = (info.get("totalCash") or 0) / 1e7
            net_debt_cr = total_debt_cr - total_cash_cr

            opm = (info.get("operatingMargins") or 0) * 100
            sector = info.get("sector") or "Other"
            industry = info.get("industry") or "General"
            high_52w = info.get("fiftyTwoWeekHigh") or price
            low_52w = info.get("fiftyTwoWeekLow") or price

            shares = info.get("sharesOutstanding") or (mcap / price if price > 0 else 1)
            fcf = info.get("freeCashflow") or 0
            fcf_per_share = fcf / shares if shares > 0 else 0

            hist = ticker.history(period="1y")
            if not hist.empty:
                hist = hist.reset_index()[["Date", "Close", "Volume"]]
                hist["Date"] = pd.to_datetime(hist["Date"]).dt.strftime("%Y-%m-%d")
                hist["Ticker"] = sym
                all_prices.append(hist)

            qf = ticker.quarterly_financials
            ttm_pat_growth = 0.0
            latest_q_sales_cr = 0.0
            latest_q_pat_cr = 0.0
            latest_q_date = ""

            if qf is not None and not qf.empty:
                rev_row = next((r for r in ["Total Revenue", "Operating Revenue"] if r in qf.index), None)
                pat_row = next((r for r in ["Net Income", "Net Income Common Stockholders"] if r in qf.index), None)

                q_dates = sorted(qf.columns, reverse=True)
                valid_q_records = []

                for dt in q_dates:
                    sales_val = float(qf.loc[rev_row, dt]) / 1e7 if (rev_row and pd.notna(qf.loc[rev_row, dt])) else np.nan
                    pat_val = float(qf.loc[pat_row, dt]) / 1e7 if (pat_row and pd.notna(qf.loc[pat_row, dt])) else np.nan

                    if pd.isna(sales_val) and pd.isna(pat_val):
                        continue

                    valid_q_records.append({
                        "Ticker": sym,
                        "Quarter": pd.to_datetime(dt).strftime("%Y-%m-%d"),
                        "Sales_Cr": round(sales_val, 2) if pd.notna(sales_val) else None,
                        "PAT_Cr": round(pat_val, 2) if pd.notna(pat_val) else None,
                    })

                if valid_q_records:
                    all_quarters.extend(valid_q_records)
                    latest_q_date = valid_q_records[0]["Quarter"]
                    latest_q_sales_cr = valid_q_records[0]["Sales_Cr"] or 0.0
                    latest_q_pat_cr = valid_q_records[0]["PAT_Cr"] or 0.0

                    pats = [r["PAT_Cr"] for r in valid_q_records if r["PAT_Cr"] is not None]
                    if len(pats) >= 6:
                        ttm_curr = sum(pats[:4])
                        ttm_prev = sum(pats[4:8]) if len(pats) >= 8 else (sum(pats[4:]) * (4 / len(pats[4:])))
                        if ttm_prev > 0:
                            ttm_pat_growth = ((ttm_curr - ttm_prev) / abs(ttm_prev)) * 100

            est_growth = ttm_pat_growth if ttm_pat_growth > 0 else 15.0
            buffett_iv, graham_iv, lynch_iv = calc_intrinsic_values(eps, fcf_per_share, est_growth)
            auto_type = auto_classify_stock(sector, industry, ttm_pat_growth, price, high_52w)

            qualified_stocks.append({
                "Ticker": sym,
                "Company": info.get("shortName", sym),
                "Sector": sector,
                "Industry": industry,
                "Auto_Stock_Type": auto_type,
                "Price": round(price, 2),
                "MarketCap_Cr": round(mcap_cr, 2),
                "Trailing_PE": round(pe, 2),
                "EPS": round(eps, 2),
                "ROE_Pct": round(roe, 2),
                "Total_Debt_Cr": round(total_debt_cr, 2),
                "Net_Debt_Cr": round(net_debt_cr, 2),
                "Debt_To_Equity": round(de_ratio, 2),
                "OPM_Pct": round(opm, 2),
                "TTM_PAT_Growth_Pct": round(ttm_pat_growth, 2),
                "Latest_Q_Date": latest_q_date,
                "Latest_Q_Sales_Cr": latest_q_sales_cr,
                "Latest_Q_PAT_Cr": latest_q_pat_cr,
                "High_52W": round(high_52w, 2),
                "Low_52W": round(low_52w, 2),
                "Buffett_IV": buffett_iv,
                "Graham_IV": graham_iv,
                "Lynch_IV": lynch_iv,
            })
            print(f"Saved {sym} [{auto_type}] | MCap: ₹{mcap_cr:,.0f} Cr | Debt: ₹{total_debt_cr:,.0f} Cr")
            time.sleep(0.15)
        except Exception as e:
            print(f"Skipped {sym}: {e}")

    stocks_df = pd.DataFrame(qualified_stocks)

    if not stocks_df.empty:
        valid_pe = stocks_df[stocks_df["Trailing_PE"] > 0]
        sector_pe_map = valid_pe.groupby("Sector")["Trailing_PE"].median().round(2).to_dict()
        stocks_df["Sectoral_PE"] = stocks_df["Sector"].map(sector_pe_map).fillna(25.0)

        # ArthaPulse Fair Value = EPS * Dynamic Sectoral Median P/E
        stocks_df["ArthaPulse_FV"] = np.where(
            (stocks_df["EPS"] > 0) & (stocks_df["Sectoral_PE"] > 0),
            np.round(stocks_df["EPS"] * stocks_df["Sectoral_PE"], 2),
            0.0,
        )

        stocks_df["Upside_ArthaPulse_Pct"] = np.where(
            (stocks_df["Price"] > 0) & (stocks_df["ArthaPulse_FV"] > 0),
            np.round(((stocks_df["ArthaPulse_FV"] - stocks_df["Price"]) / stocks_df["Price"]) * 100, 2),
            np.nan,
        )

        def calc_3yr_cagr(row):
            if row["Trailing_PE"] <= 0 or row["Sectoral_PE"] <= 0:
                return 0.0
            g = max(0.05, min(row["TTM_PAT_Growth_Pct"] / 100.0, 0.25))
            pe_adj = (row["Sectoral_PE"] / row["Trailing_PE"]) ** (1 / 3)
            cagr = ((1 + g) * pe_adj) - 1
            return round(cagr * 100, 2)

        stocks_df["Expected_3Y_CAGR_Pct"] = stocks_df.apply(calc_3yr_cagr, axis=1)

    stocks_df.to_sql("qualified_stocks", conn, if_exists="replace", index=False)
    if all_prices:
        pd.concat(all_prices, ignore_index=True).to_sql("daily_prices", conn, if_exists="replace", index=False)
    if all_quarters:
        pd.DataFrame(all_quarters).to_sql("quarterly_results", conn, if_exists="replace",index=False)

    conn.commit()
    conn.close()
    print(f"Done! Saved {len(stocks_df)} stocks > ₹{MIN_MCAP_CR} Cr into stocks.db.")


if __name__ == "__main__":
    main()