# EarningsEdge — Pre-Earnings & ACF 10-K Valuation Terminal

A unified US equities pre-earnings strategy scanner, corporate finance (ACF 10-K) valuation terminal, and historical performance database.

## Features

- **Today & +1 Day (`PASS`-Only) Default Scanner**: Scans US exchanges (`NYSE`, `NASDAQ`, `AMEX`) for upcoming earnings, defaulting strictly to companies that **passed** your Teacher Strategy filters and report **Today** or **Tomorrow (1 day before)**.
- **15-Column Earnings Strategy Engine**: `Date`, `Timing` (`BMO`/`AMC`), `Ticker`, `Price`, `Perf Quarter`, `Earnings Volatility`, `DMI`, `ADX`, `RSI`, `Relative Volume` (`GOOD`/`BAD`), `Volatility Weekly`, `EMA 200`, `Shares Float`, `Inst Ownership`, `Short Float`, `Perf Others` (`X/6`).
- **Integrated ACF 10-K Valuation Engine**: Live SEC EDGAR 10-K XBRL statements, 100-point 5-Pillar Scorecard (`LO1–LO5`), Adaptive DCF/DDM/Multiples Router, 1,000-trial Monte Carlo simulator, `3×3` WACC × `g` Sensitivity Table, Recession Working Capital Stress Test, and Long-Only Basket Screener.
- **Persistent History Database & 1–2 Month Performance Lab**: Automatically archives `PASS` scans into **PostgreSQL** (`DATABASE_URL`, e.g. Neon/Supabase) in the cloud or **SQLite** locally (`data/earnings_history.db`), with realized outcome tracking (`Pre-Earn %`, `Post-1D %`, `Post-5D %`) and Trade Journal.

---

## Run Locally

```bash
./start.sh
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765).

---

## Free Cloud Deployment (Render or Hugging Face Spaces + Neon Free Postgres)

### Step 1 — Create a Free Cloud Postgres Database (Neon)
1. Sign up free at **neon.tech** and create a project.
2. Copy your Postgres connection string (`postgresql://user:pass@ep-xxx.neon.tech/neondb?sslmode=require`).

### Step 2A — Deploy on Render.com (Free Tier)
1. Push this folder (`earnings-strategy-terminal/`) to a GitHub repository.
2. On **render.com**, click **New + → Blueprint** (or **Web Service**) and select your repo (`render.yaml` is already configured).
3. Add environment variable **`DATABASE_URL`** = your Neon connection string.
4. Click **Deploy**. Check `/api/health` to confirm `"db_backend": "PostgreSQL"`.

### Step 2B — Deploy on Hugging Face Spaces (Free Docker Space)
1. On **huggingface.co/new-space**, select **Docker** (Blank) and Hardware: **CPU basic (Free)**.
2. Upload the project files (`Dockerfile`, `requirements.txt`, `backend/`, `frontend/`, `start.sh`).
3. In **Settings → Variables and secrets**, add Secret **`DATABASE_URL`** = your Neon connection string.
4. The app automatically starts on port `7860`.
