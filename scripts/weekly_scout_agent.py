#!/usr/bin/env python3
"""Weekly 2027 NRL Pre-Season & Round Scout Agent.

Supports:
  --dry-run : Validates data/latest_round.json through parse_weekly_json() (no API key needed).
  Live mode : Uses google-genai with Google Search grounding to gather 2027 NRL 18-team
              fixtures, odds, injuries, signings (incl. Perth Bears), and Fantasy projections,
              validates strictly before atomic write, and optionally uploads to GCS.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import nrl_supercoach_engine as eng  # noqa: E402

DEFAULT_OUTPUT = REPO_ROOT / "data" / "latest_round.json"
DEFAULT_MODEL = "gemini-3.5-flash-lite"


def strip_markdown_fences(raw_text: str) -> str:
    """Remove leading/trailing markdown code fences (e.g. ```json ... ```) cleanly."""
    text = (raw_text or "").strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        return fence_match.group(1).strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1].strip()
    return text.strip()


def validate_feed_json(raw_json: str, *, min_matches: int = 1, min_players: int = 14) -> Tuple[bool, str, Dict[str, Any]]:
    """Validate raw JSON text strictly through eng.parse_weekly_json()."""
    cleaned = strip_markdown_fences(raw_json)
    try:
        json.loads(cleaned)
    except Exception as exc:
        return False, f"JSON syntax error: {exc}", {}

    parsed = eng.parse_weekly_json(cleaned)
    matches = parsed.get("matches") or []
    players = parsed.get("players") or []
    notes = parsed.get("notes") or ""

    if len(matches) < min_matches:
        return False, f"Expected at least {min_matches} valid matches, got {len(matches)}.", parsed
    if len(players) < min_players:
        return False, f"Expected at least {min_players} valid players, got {len(players)}.", parsed
    if "supercoach" in notes.lower():
        return False, "Trademark check failed: 'SuperCoach' wording found in notes.", parsed
    return True, "OK", parsed


def atomic_write_json(payload: Dict[str, Any], path: Path) -> None:
    """Atomically write formatted JSON using a temp file + fsync + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def upload_to_gcs(local_path: Path, bucket_name: str, blob_name: str) -> str:
    """Upload validated JSON feed to Google Cloud Storage."""
    from google.cloud import storage  # Lazy import so --dry-run stays dependency-free

    client = storage.Client()
    bucket = client.bucket(bucket_name)
    blob = bucket.blob(blob_name)
    blob.cache_control = "public, max-age=300"
    blob.upload_from_filename(str(local_path), content_type="application/json")
    return f"gs://{bucket_name}/{blob_name}"


def build_scout_prompt(target_round: int, retry_feedback: str = "") -> str:
    """Construct the grounded 2027 18-team NRL scout prompt (trademark-safe Fantasy wording only)."""
    clubs = ", ".join(eng.NRL_TEAMS)
    base_prompt = f"""You are an NRL 2027 pre-season & weekly analytics scout.
Use Google Search grounding to gather the latest 2027 NRL Round {target_round} fixtures, early bookmaker decimal odds, team news, injuries, key signings, and Fantasy salary-cap projections across ALL 18 NRL clubs (including the expansion Perth Bears).

Canonical 18 club names: {clubs} (use "Bears" or "Perth Bears" for Perth).
Allowed Fantasy positions: HOK, FRF, 2RF, HLF, CTR, FLB.
IMPORTANT: Never use the trademarked word "SuperCoach" anywhere in your output. Use "Fantasy" or "Salary Cap" only.

Return ONLY a single valid JSON object (no markdown fences, no commentary) matching this exact schema:
{{
  "round": {target_round},
  "updated_at": "<ISO-8601 UTC timestamp e.g. 2027-02-24T06:00:00Z>",
  "source": "Weekly Scout Agent (Gemini Grounded)",
  "notes": "<Concise 3-5 sentence 2027 Round {target_round} scout briefing covering key injuries, signings, Perth Bears news, and Fantasy value watches>",
  "matches": [
    {{
      "matchup": "Team A vs Team B (Date, Venue)",
      "market": "H2H",
      "selection": "Team A",
      "odds": 1.90,
      "win_prob_pct": 54.5
    }}
  ],
  "players": [
    {{
      "position": "HLF",
      "player": "Player Name",
      "team": "Panthers",
      "price": 850000,
      "breakeven": 72,
      "projected": 84,
      "bye_rounds": "12,15"
    }}
  ]
}}

Requirements:
- Include all 9 Round {target_round} matches with realistic decimal odds (> 1.05) and win_prob_pct (10..90).
- Include at least 20 Fantasy players covering all 6 positions (at least 1 HOK, 2 FRF, 3 2RF, 2 HLF, 4 CTR, 2 FLB) and at least 2 Perth Bears players.
- Clearly note in "notes" if lines/projections are pre-season estimates ahead of official team lists.
"""
    if retry_feedback:
        base_prompt += f"\nPREVIOUS ATTEMPT FAILED VALIDATION: {retry_feedback}\nFix this issue and return ONLY valid JSON.\n"
    return base_prompt


def run_dry_run(output_path: Path) -> int:
    """Validate existing latest_round.json through parse_weekly_json() without API calls."""
    if not output_path.exists():
        print(f"[ERROR] Feed file not found: {output_path}", file=sys.stderr)
        return 1
    raw = output_path.read_text(encoding="utf-8")
    ok, msg, parsed = validate_feed_json(raw)
    if not ok:
        print(f"[FAIL] {output_path}: {msg}", file=sys.stderr)
        return 1

    matches = parsed["matches"]
    players = parsed["players"]
    bears_players = [p for p in players if p.get("team") == "Bears"]
    print(f"[OK] Dry-run validation passed: {output_path}")
    print(f"  Round      : {parsed.get('round')}")
    print(f"  Updated At : {parsed.get('updated_at')}")
    print(f"  Source     : {parsed.get('source')}")
    print(f"  Matches    : {len(matches)}")
    print(f"  Players    : {len(players)} (Perth Bears normalized: {len(bears_players)})")
    notes = parsed.get("notes") or ""
    print(f"  Notes      : {notes[:140]}{'...' if len(notes) > 140 else ''}")
    return 0


def run_live(output_path: Path, target_round: int, gcs_bucket: str, gcs_blob: str) -> int:
    """Query Gemini with Google Search grounding, validate strictly, write atomically, and optionally upload."""
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        print("[ERROR] GEMINI_API_KEY environment variable is required for live mode.", file=sys.stderr)
        return 1

    model_name = (os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL).strip() or DEFAULT_MODEL
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        print(f"[ERROR] google-genai SDK not installed ({exc}). Install scripts/requirements-agent.txt.", file=sys.stderr)
        return 1

    client = genai.Client(api_key=api_key)
    last_error = ""
    parsed: Dict[str, Any] = {}

    for attempt in range(1, 3):
        prompt = build_scout_prompt(target_round, retry_feedback=last_error)
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    temperature=0.2,
                ),
            )
            raw_text = getattr(resp, "text", "") or ""
        except Exception as exc:
            last_error = f"API call error on attempt {attempt}: {exc}"
            print(f"[WARN] {last_error}", file=sys.stderr)
            continue

        ok, msg, candidate = validate_feed_json(raw_text)
        if ok:
            parsed = candidate
            break
        last_error = f"Attempt {attempt} validation failed: {msg}"
        print(f"[WARN] {last_error}", file=sys.stderr)
    else:
        print(
            f"[ERROR] Scout agent failed after 2 attempts ({last_error}). "
            f"Existing {output_path} was NOT overwritten.",
            file=sys.stderr,
        )
        return 1

    now_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out_payload = {
        "round": parsed.get("round") or target_round,
        "updated_at": parsed.get("updated_at") or now_iso,
        "source": parsed.get("source") or f"Weekly Scout Agent ({model_name})",
        "notes": parsed.get("notes") or "",
        "matches": parsed["matches"],
        "players": parsed["players"],
    }

    atomic_write_json(out_payload, output_path)
    print(
        f"[OK] Wrote {len(out_payload['matches'])} matches & {len(out_payload['players'])} players "
        f"for Round {out_payload['round']} -> {output_path}"
    )

    if gcs_bucket:
        uri = upload_to_gcs(output_path, gcs_bucket, gcs_blob)
        print(f"[OK] Uploaded feed -> {uri}")

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="2027 NRL Weekly Scout Agent (18-Team Feed Updater)")
    parser.add_argument("--dry-run", action="store_true", help="Validate local latest_round.json without API calls.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Target JSON feed path.")
    parser.add_argument("--round", type=int, default=1, help="Target NRL round number (1-27).")
    parser.add_argument("--gcs-bucket", default=os.environ.get("GCS_BUCKET", ""), help="Optional GCS bucket for upload.")
    parser.add_argument("--gcs-blob", default=os.environ.get("GCS_BLOB", "latest_round.json"), help="GCS object name.")
    args = parser.parse_args()

    if args.dry_run:
        return run_dry_run(args.output)
    return run_live(args.output, max(1, min(27, args.round)), args.gcs_bucket.strip(), args.gcs_blob.strip())


if __name__ == "__main__":
    raise SystemExit(main())
