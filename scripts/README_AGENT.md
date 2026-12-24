# Weekly 2027 NRL Scout Agent

Standalone grounded scout agent that updates `data/latest_round.json` (and optionally uploads it to Google Cloud Storage) for the **NRL Weekly Command Centre** without adding heavy AI/GCS dependencies to the web app container.

## 1. Dry-Run Validation (No API Key Required)
Validates `data/latest_round.json` strictly through `nrl_supercoach_engine.parse_weekly_json()`:

```powershell
Set-Location 'C:\projects\nrl-command-centre'
py -3.14 scripts\weekly_scout_agent.py --dry-run
```

## 2. Live Local Run (Gemini + Google Search Grounding)
Install agent-only dependencies in a separate environment or locally, then run:

```powershell
Set-Location 'C:\projects\nrl-command-centre'
pip install -r scripts\requirements-agent.txt

$env:GEMINI_API_KEY = "YOUR_GEMINI_API_KEY"
# Optional: override model (default: gemini-3.5-flash-lite)
# $env:GEMINI_MODEL = "gemini-3.5-flash-lite"

py -3.14 scripts\weekly_scout_agent.py --round 1
```

To also publish straight to Google Cloud Storage:

```powershell
py -3.14 scripts\weekly_scout_agent.py --round 1 --gcs-bucket YOUR_BUCKET_NAME --gcs-blob latest_round.json
```

## 3. Wire `NRL_FEED_URL` to Cloud Run (`nrl-analytics-hub`)
Once `latest_round.json` is hosted at a public HTTPS URL (e.g., a public GCS bucket object `https://storage.googleapis.com/<YOUR_BUCKET>/latest_round.json` or GitHub raw URL):

```powershell
gcloud run services update nrl-analytics-hub `
  --region=australia-southeast1 `
  --set-env-vars="NRL_FEED_URL=https://storage.googleapis.com/YOUR_BUCKET_NAME/latest_round.json"
```

The Streamlit web app checks `NRL_FEED_URL` first (5-second timeout, 15-minute cache), falls back to bundled `data/latest_round.json`, and finally falls back to built-in defaults if unreachable.

## 4. Optional: Deploy as a Weekly Cloud Run Job
Build and deploy `scripts/Dockerfile.agent` as a scheduled Cloud Run Job (e.g., every Tuesday after NRL Team Lists Tuesday) with `GEMINI_API_KEY` stored in Secret Manager and `GCS_BUCKET` set as an env var.
