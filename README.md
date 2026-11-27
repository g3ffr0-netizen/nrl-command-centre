# NRL Weekly Command Centre

A clean, fast **NRL Betting (`0.10x` Fractional Kelly) + SuperCoach NRL Squad & Round Planner** built with Python and Streamlit.

## Features
- **One Simple Weekly CSV Input (`nrl_app.py`):** Upload or paste one CSV containing both `MATCH` rows (decimal odds & win probabilities) and `PLAYER` rows (SuperCoach price, breakeven, projected score, bye rounds).
- **Auto +EV Predictions & Bet Ledger:** Ranks weekly markets by Expected Value (`EV%`), applies conservative `0.10x` fractional Kelly sizing with `%` bankroll and optional `$` caps, enforces `$0.00` stake on non-+EV or invalid inputs, and tracks round P&L and CSV exports.
- **SuperCoach NRL Optimizer:** Automatically builds the highest-projected salary-cap-legal 14-player squad (`HOK`, `FRF`, `2RF`, `HLF`, `CTR`, `FLB`), assigns **Captain (C)** and **Vice-Captain (VC)** with automatic VC bye fallback, and tracks bye coverage and breakeven risers.

## Streamlit Cloud Entrypoint
- **Main file path:** `nrl_app.py` (or `apex_file_utility.py`)

## Local Run & Tests
```powershell
pip install -r requirements.txt
streamlit run nrl_app.py
python -m unittest discover -s tests -v
```
