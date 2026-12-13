import sqlite3
import pandas as pd
import yfinance as yf

SHEET_ID = "YOUR_SPREADSHEET_ID_HERE"
THESIS_URL = f"https://docs.google.com/spreadsheets/d/e/2PACX-1vRO2RXtHi9zrVmRsegL7ldOnBXFUqxNNdiCg-9githWinLRvVaziXgbJJuZ6YHcJO1gGD3qcUXUiagD/pub?gid=0&single=true&output=csv"
NEWS_URL = f"https://docs.google.com/spreadsheets/d/e/2PACX-1vRO2RXtHi9zrVmRsegL7ldOnBXFUqxNNdiCg-9githWinLRvVaziXgbJJuZ6YHcJO1gGD3qcUXUiagD/pub?gid=1563989578&single=true&output=csv"

MIN_MCAP_CR = 5000  # ₹5,000 Crores threshold

def main():
    conn = sqlite3.connect("stocks.db")

    # 1. Load Thesis & News from Google Sheets
    thesis_df = pd.read_csv(THESIS_URL)
    news_df = pd.read_csv(NEWS_URL)
    thesis_df.to_sql("thesis", conn, if_exists="replace", index=False)
    news_df.to_sql("news_impact", conn, if_exists="replace", index=False)

    # 2. Load universe.csv (keep EQ and BE series, skip REITs/RR)
    universe_df = pd.read_csv("universe.csv")
    if "Series" in universe_df.columns:
        universe_df = universe_df[universe_df["Series"].isin(["EQ", "BE"])]
    symbols = universe_df["Symbol"].dropna().unique().tolist()

    qualified_stocks = []
    price_rows = []
    quarterly_rows = []

    for sym in symbols:
        clean_sym = str(sym).strip().upper()
        ticker = yf.Ticker(f"{clean_sym}.NS")
        try:
            info = ticker.fast_info
            mcap_cr = (getattr(info, "market_cap", 0) or 0) / 1e7
            if mcap_cr < MIN_MCAP_CR:
                continue

            qualified_stocks.append({
                "Ticker": clean_sym,
                "Market_Cap_Cr": round(mcap_cr, 2),
                "CMP": round(float(getattr(info, "last_price", 0) or 0), 2)
            })

            hist = ticker.history(period="1y").reset_index()
            for _, row in hist.iterrows():
                price_rows.append({
                    "Ticker": clean_sym,
                    "Date": str(row["Date"])[:10],
                    "Close": round(float(row["Close"]), 2)
                })

            q_fin = ticker.quarterly_financials
            if q_fin is not None and not q_fin.empty:
                for col_date in q_fin.columns:
                    sales = q_fin.loc["Total Revenue", col_date] if "Total Revenue" in q_fin.index else None
                    ebitda = q_fin.loc["EBITDA", col_date] if "EBITDA" in q_fin.index else None
                    pat = q_fin.loc["Net Income", col_date] if "Net Income" in q_fin.index else None
                    quarterly_rows.append({
                        "Ticker": clean_sym,
                        "Quarter": str(col_date)[:10],
                        "Sales_Cr": round(float(sales) / 1e7, 2) if pd.notna(sales) else None,
                        "EBITDA_Cr": round(float(ebitda) / 1e7, 2) if pd.notna(ebitda) else None,
                        "PAT_Cr": round(float(pat) / 1e7, 2) if pd.notna(pat) else None
                    })
        except Exception:
            continue

    pd.DataFrame(qualified_stocks).to_sql("qualified_stocks", conn, if_exists="replace", index=False)
    pd.DataFrame(price_rows).to_sql("daily_prices", conn, if_exists="replace", index=False)
    pd.DataFrame(quarterly_rows).to_sql("quarterly_results", conn, if_exists="replace", index=False)

    conn.commit()
    conn.close()
    print(f"Done! Saved {len(qualified_stocks)} stocks > ₹{MIN_MCAP_CR} Cr.")

if __name__ == "__main__":
    main()