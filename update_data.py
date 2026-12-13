import sqlite3
import time
from datetime import datetime, timedelta
import pandas as pd
import requests
from bs4 import BeautifulSoup
import yfinance as yf

THESIS_URL = "https://docs.google.com/spreadsheets/d/e/2PACX-1vRO2RXtHi9zrVmRsegL7ldOnBXFUqxNNdiCg-9githWinLRvVaziXgbJJuZ6YHcJO1gGD3qcUXUiagD/pub?gid=0&single=true&output=csv"
SHAREHOLDING_URL = "https://docs.google.com/spreadsheets/d/e/2PACX-1vRO2RXtHi9zrVmRsegL7ldOnBXFUqxNNdiCg-9githWinLRvVaziXgbJJuZ6YHcJO1gGD3qcUXUiagD/pub?gid=129223813&single=true&output=csv"
NEWS_URL = "https://docs.google.com/spreadsheets/d/e/2PACX-1vRO2RXtHi9zrVmRsegL7ldOnBXFUqxNNdiCg-9githWinLRvVaziXgbJJuZ6YHcJO1gGD3qcUXUiagD/pub?gid=1563989578&single=true&output=csv"

MIN_MCAP_CR = 5000  # ₹5,000 Crores threshold

POS_WORDS = {"surge", "jump", "gain", "profit", "growth", "win", "order", "upgrade", "buy", "high", "bull", "dividend", "expansion", "approval", "beat", "strong", "rise", "rally"}
NEG_WORDS = {"drop", "fall", "loss", "slump", "downgrade", "sell", "low", "bear", "cut", "penalty", "fine", "probe", "fraud", "weak", "miss", "decline", "crash", "lawsuit"}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

def classify_headline(title):
    words = set(title.lower().replace(",", "").replace(".", "").split())
    if words & POS_WORDS and not (words & NEG_WORDS):
        return "Good"
    elif words & NEG_WORDS and not (words & POS_WORDS):
        return "Bad"
    return "Neutral"

def fetch_screener_shareholding(symbol):
    """Fetches last 3 quarters of FII and DII shareholding % directly from Screener.in."""
    rows = []
    for mode in ["consolidated", ""]:
        url = f"https://screener.in{symbol}/{mode}/" if mode else f"https://screener.in{symbol}/"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=10)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            sh_section = soup.find("section", id="shareholding")
            if not sh_section:
                continue
            table = sh_section.find("table", class_="data-table")
            if not table:
                continue

            headers = [th.get_text(strip=True) for th in table.find("thead").find_all("th")]
            quarters = headers[1:]

            fii_vals, dii_vals = [], []
            for tr in table.find("tbody").find_all("tr"):
                cells = [td.get_text(strip=True).replace("%", "") for td in tr.find_all("td")]
                if not cells:
                    continue
                row_label = cells[0].lower()
                if "fii" in row_label:
                    fii_vals = cells[1:]
                elif "dii" in row_label:
                    dii_vals = cells[1:]

            if quarters and (fii_vals or dii_vals):
                for i, qtr in enumerate(quarters):
                    fii = float(fii_vals[i]) if i < len(fii_vals) and fii_vals[i] else 0.0
                    dii = float(dii_vals[i]) if i < len(dii_vals) and dii_vals[i] else 0.0
                    rows.append({
                        "Ticker": symbol,
                        "Quarter": qtr,
                        "FII_Pct": fii,
                        "DII_Pct": dii
                    })
                return rows[-3:]
        except Exception:
            continue
    return rows

def main():
    conn = sqlite3.connect("stocks.db")

    # 1. Load Thesis & Manual News from Google Sheets
    thesis_df = pd.read_csv(THESIS_URL)
    thesis_df.columns = thesis_df.columns.str.strip()
    thesis_df.to_sql("thesis", conn, if_exists="replace", index=False)

    news_df = pd.read_csv(NEWS_URL)
    news_df.columns = news_df.columns.str.strip()
    news_df.to_sql("news_impact", conn, if_exists="replace", index=False)

    # Load manual FII/DII data from Google Sheet 'Shareholding' tab
    sheet_sh_rows = []
    sheet_sh_tickers = set()
    try:
        sh_df = pd.read_csv(SHAREHOLDING_URL)
        sh_df.columns = sh_df.columns.str.strip()
        if "Ticker" in sh_df.columns and not sh_df.dropna(subset=["Ticker"]).empty:
            sh_df["Ticker"] = sh_df["Ticker"].astype(str).str.strip().str.upper()
            sheet_sh_rows = sh_df.to_dict("records")
            sheet_sh_tickers = set(sh_df["Ticker"].unique())
    except Exception:
        pass

    thesis_tickers = set(thesis_df["Ticker"].dropna().astype(str).str.strip().str.upper().tolist()) if "Ticker" in thesis_df.columns else set()

    # 2. Load universe.csv
    universe_df = pd.read_csv("universe.csv")
    if "Series" in universe_df.columns:
        universe_df = universe_df[universe_df["Series"].isin(["EQ", "BE"])]
    symbols = universe_df["Symbol"].dropna().unique().tolist()

    qualified_stocks = []
    price_rows = []
    quarterly_rows = []
    auto_news_rows = []
    shareholding_rows = list(sheet_sh_rows)
    cutoff_date = datetime.now() - timedelta(days=15)

    for sym in symbols:
        clean_sym = str(sym).strip().upper()
        ticker = yf.Ticker(f"{clean_sym}.NS")
        try:
            info = ticker.fast_info
            mcap_cr = (getattr(info, "market_cap", 0) or 0) / 1e7
            if mcap_cr < MIN_MCAP_CR:
                continue

            full_info = ticker.info or {}
            inst_pct = full_info.get("heldPercentInstitutions")
            insider_pct = full_info.get("heldPercentInsiders")

            qualified_stocks.append({
                "Ticker": clean_sym,
                "Market_Cap_Cr": round(mcap_cr, 2),
                "CMP": round(float(getattr(info, "last_price", 0) or 0), 2),
                "Institutions_Pct": round(inst_pct * 100, 2) if inst_pct is not None else None,
                "Promoter_Pct": round(insider_pct * 100, 2) if insider_pct is not None else None
            })

            # Auto-fetch FII & DII from Screener.in if tracked in Thesis and not already in Google Sheet
            if clean_sym in thesis_tickers and clean_sym not in sheet_sh_tickers:
                sh_data = fetch_screener_shareholding(clean_sym)
                if sh_data:
                    shareholding_rows.extend(sh_data)
                time.sleep(1.5)

            # 1-Year Daily Prices
            hist = ticker.history(period="1y").reset_index()
            for _, row in hist.iterrows():
                price_rows.append({
                    "Ticker": clean_sym,
                    "Date": str(row["Date"])[:10],
                    "Close": round(float(row["Close"]), 2)
                })

            # Quarterly Financials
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

            # Last 15 Days News
            raw_news = ticker.news or []
            for item in raw_news:
                content = item.get("content", item)
                title = content.get("title", "")
                pub_str = content.get("pubDate", "")
                publisher = content.get("provider", {}).get("displayName", "Market News") if isinstance(content.get("provider"), dict) else item.get("publisher", "Market News")
                link = content.get("canonicalUrl", {}).get("url", "") if isinstance(content.get("canonicalUrl"), dict) else item.get("link", "")

                pub_dt = None
                if pub_str:
                    try:
                        pub_dt = datetime.fromisoformat(pub_str.replace("Z", "+00:00")).replace(tzinfo=None)
                    except Exception:
                        pass
                elif "providerPublishTime" in item:
                    pub_dt = datetime.fromtimestamp(item["providerPublishTime"])

                if pub_dt and pub_dt >= cutoff_date and title:
                    auto_news_rows.append({
                        "Ticker": clean_sym,
                        "Date": pub_dt.strftime("%Y-%m-%d"),
                        "Sentiment": classify_headline(title),
                        "Headline": title,
                        "Source": publisher,
                        "Link": link
                    })
        except Exception:
            continue

    pd.DataFrame(qualified_stocks).to_sql("qualified_stocks", conn, if_exists="replace", index=False)
    pd.DataFrame(price_rows).to_sql("daily_prices", conn, if_exists="replace", index=False)
    pd.DataFrame(quarterly_rows).to_sql("quarterly_results", conn, if_exists="replace", index=False)
    pd.DataFrame(auto_news_rows).to_sql("market_news_15d", conn, if_exists="replace", index=False)
    if shareholding_rows:
        pd.DataFrame(shareholding_rows).to_sql("shareholding", conn, if_exists="replace", index=False)

    conn.commit()
    conn.close()
    print(f"Done! Saved {len(qualified_stocks)} stocks > ₹{MIN_MCAP_CR} Cr.")

if __name__ == "__main__":
    main()
