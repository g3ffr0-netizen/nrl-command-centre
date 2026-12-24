#!/usr/bin/env python3
"""Apex NRL Weekly Command Centre — One Simple Weekly Input -> Predictions + SuperCoach Team."""

from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd
import streamlit as st

import nrl_supercoach_engine as eng

LOCAL_FEED_PATH = Path(__file__).resolve().parent / "data" / "latest_round.json"


def render_save_widget(default_filename: str, data_content: str, file_extension: str = ".csv") -> None:
    """Universal save/download widget (preserved for backwards compatibility with sibling apps)."""
    st.markdown("---")
    st.subheader("💾 Export & Save Data")
    col1, col2 = st.columns([2, 1])
    with col1:
        f_name = st.text_input("Export File Name", default_filename, key=f"save_name_{default_filename}")
    with col2:
        f_ext = st.selectbox(
            "Format",
            [".csv", ".txt", ".json", ".md", ".py"],
            index=0,
            key=f"save_ext_{default_filename}",
        )
    if f_name.strip() and data_content.strip():
        ext = f_ext if f_ext.startswith(".") else f".{f_ext}"
        clean_name = re.sub(r'[<>:"/\\|?*]', "_", f_name).strip() or "export_data"
        filename = f"{clean_name}{ext}"
        mime_map = {
            ".csv": "text/csv",
            ".txt": "text/plain",
            ".json": "application/json",
            ".md": "text/markdown",
            ".py": "text/x-python",
        }
        st.download_button(
            label=f"📥 Download {filename}",
            data=data_content,
            file_name=filename,
            mime=mime_map.get(ext, "text/plain"),
        )


def _is_cloud_env() -> bool:
    return bool(
        os.environ.get("STREAMLIT_SHARING_MODE")
        or os.environ.get("STREAMLIT_CLOUD")
        or os.environ.get("K_SERVICE")
    )


@st.cache_data(ttl=900, show_spinner=False)
def _fetch_remote_feed(url: str) -> Optional[str]:
    """Fetch remote latest_round.json with a strict 5-second timeout; never raises."""
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "nrl-command-centre/2027"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception:
        return None


def _build_state_from_feed(parsed: Dict[str, Any], *, origin: str) -> Dict[str, Any]:
    """Build a full workspace state dict from a validated feed payload."""
    base = eng.default_workspace_state(include_sample_squad=True)
    matches = parsed.get("matches") or base["matches"]
    players = parsed.get("players") or base["player_pool"]
    round_num = parsed.get("round") or base["settings"]["current_round"]
    settings = eng.sanitize_settings({**base["settings"], "current_round": round_num})
    squad = (
        eng.optimize_supercoach_team(
            players,
            current_round=settings["current_round"],
            salary_cap=settings["salary_cap"],
        )
        if players
        else base["squad"]
    )
    return {
        "settings": settings,
        "weekly_csv": eng.export_weekly_csv(matches, players),
        "matches": matches,
        "player_pool": players,
        "bets": [],
        "squad": squad,
        "feed_meta": {
            "round": settings["current_round"],
            "updated_at": parsed.get("updated_at") or "Built-in default",
            "source": parsed.get("source") or origin,
            "notes": parsed.get("notes") or "",
            "origin": origin,
        },
    }


def _load_latest_feed() -> Dict[str, Any]:
    """Auto-load weekly feed in strict fallback order: NRL_FEED_URL -> data/latest_round.json -> built-in defaults."""
    remote_url = (os.environ.get("NRL_FEED_URL") or "").strip()
    if remote_url:
        raw_remote = _fetch_remote_feed(remote_url)
        if raw_remote:
            parsed_remote = eng.parse_weekly_json(raw_remote)
            if parsed_remote["matches"] or parsed_remote["players"]:
                return _build_state_from_feed(parsed_remote, origin="Remote Feed (NRL_FEED_URL)")

    if LOCAL_FEED_PATH.exists():
        try:
            raw_local = LOCAL_FEED_PATH.read_text(encoding="utf-8")
            parsed_local = eng.parse_weekly_json(raw_local)
            if parsed_local["matches"] or parsed_local["players"]:
                return _build_state_from_feed(parsed_local, origin="Local Seed (data/latest_round.json)")
        except Exception:
            pass

    base = eng.default_workspace_state(include_sample_squad=True)
    base["feed_meta"] = {
        "round": base["settings"]["current_round"],
        "updated_at": "Built-in default",
        "source": "Built-in Sample Slate",
        "notes": "",
        "origin": "Built-in Fallback",
    }
    return base


def _init_state() -> None:
    if "nrl_state" not in st.session_state:
        if _is_cloud_env() or not eng.DEFAULT_STATE_FILE.exists():
            st.session_state.nrl_state = _load_latest_feed()
        else:
            st.session_state.nrl_state = eng.load_workspace_state()
    if "sc_editor_ver" not in st.session_state:
        st.session_state.sc_editor_ver = 0
    if "input_editor_ver" not in st.session_state:
        st.session_state.input_editor_ver = 0
    if "player_pool" not in st.session_state.nrl_state:
        parsed_init = eng.parse_weekly_csv(st.session_state.nrl_state.get("weekly_csv") or eng.SAMPLE_WEEKLY_CSV)
        st.session_state.nrl_state["player_pool"] = parsed_init["players"]
    if "feed_meta" not in st.session_state.nrl_state:
        fallback_feed = _load_latest_feed()
        st.session_state.nrl_state["feed_meta"] = fallback_feed.get("feed_meta") or {
            "round": st.session_state.nrl_state.get("settings", {}).get("current_round", 1),
            "updated_at": "Local workspace",
            "source": "Saved Local Session",
            "notes": "",
            "origin": "Local Session",
        }


def _save() -> None:
    if _is_cloud_env():
        return
    try:
        eng.save_workspace_state(st.session_state.nrl_state)
    except OSError as exc:
        st.warning(f"Could not save locally: {exc}")


def _bump_editor() -> None:
    st.session_state.sc_editor_ver = int(st.session_state.get("sc_editor_ver", 0)) + 1


def _bump_input_editors() -> None:
    st.session_state.input_editor_ver = int(st.session_state.get("input_editor_ver", 0)) + 1


def main() -> None:
    st.set_page_config(page_title="NRL Weekly Command Centre", page_icon="🏉", layout="wide")
    _init_state()
    state = st.session_state.nrl_state
    cfg = eng.sanitize_settings(state.get("settings") or {})

    st.title("🏉 NRL Weekly Command Centre")
    st.caption("Weekly Odds & Projections → Auto +EV Predictions (Fractional Kelly) & Optimal Salary Cap Fantasy Squad")
    st.info(
        "**2027 Pre-Season Free Preview** — Test the sample slate or enter your own odds and player projections now. "
        "Automated weekly round updates launch ahead of Round 1, 2027."
    )

    # ------------------------------------------------------------------ Sidebar
    with st.sidebar:
        st.header("Round & Bankroll")
        st.caption("Quick Bankroll Presets")
        p1, p2, p3 = st.columns(3)
        if p1.button("$5", width="stretch", help="Casual $5 punter (20% cap = $1 max/game)"):
            state["settings"] = eng.sanitize_settings({**cfg, "bankroll": 5.0, "kelly_fraction": 0.20, "max_bet_pct": 20.0, "max_bet_dollar": 0.0, "min_edge_pct": 2.0})
            _save()
            st.rerun()
        if p2.button("$50", width="stretch", help="Weekend $50 punter (10% cap = $5 max/game)"):
            state["settings"] = eng.sanitize_settings({**cfg, "bankroll": 50.0, "kelly_fraction": 0.15, "max_bet_pct": 10.0, "max_bet_dollar": 0.0, "min_edge_pct": 2.0})
            _save()
            st.rerun()
        if p3.button("$1k", width="stretch", help="Standard $1,000 bankroll (0.10x Kelly, 2% cap = $20 max)"):
            state["settings"] = eng.sanitize_settings({**cfg, "bankroll": 1000.0, "kelly_fraction": 0.10, "max_bet_pct": 2.0, "max_bet_dollar": 0.0, "min_edge_pct": 2.0})
            _save()
            st.rerun()

        current_round = int(st.number_input("NRL Round", min_value=1, max_value=27, value=int(cfg["current_round"]), step=1))
        bankroll = float(
            st.number_input(
                "Bankroll ($)",
                min_value=1.0,
                value=float(cfg["bankroll"]),
                step=5.0,
                format="%.2f",
                help="Scale all the way down to $1.00. Type any exact amount (e.g. 5, 20, 50, 1000).",
            )
        )
        kelly_frac = float(
            st.slider(
                "Kelly Multiplier",
                min_value=0.05,
                max_value=0.50,
                value=float(cfg["kelly_fraction"]),
                step=0.05,
                help="0.10x = conservative smooth growth (recommended). Higher = bigger bets & bigger swings.",
            )
        )
        max_bet_pct = float(
            st.slider(
                "Max Bet Cap (%)",
                min_value=0.5,
                max_value=25.0,
                value=float(cfg["max_bet_pct"]),
                step=0.5,
                help="Max % of bankroll on any single game. For small bankrolls ($5-$50), use 10%-20%.",
            )
        )
        max_bet_dollar = float(
            st.number_input(
                "Optional $ Cap (0 = off)",
                min_value=0.0,
                value=float(cfg["max_bet_dollar"]),
                step=1.0,
                format="%.2f",
                help="Hard dollar limit per bet (e.g. $5.00 max per game). Set 0 to use % cap only.",
            )
        )
        min_edge_pct = float(
            st.slider(
                "Min EV% Filter",
                min_value=0.0,
                max_value=15.0,
                value=float(cfg["min_edge_pct"]),
                step=0.5,
                help="Minimum expected value required before a bet is recommended. 2%-3% filters out noise.",
            )
        )
        salary_cap = int(st.number_input("Salary Cap ($)", min_value=1_000_000, max_value=20_000_000, value=int(cfg["salary_cap"]), step=100_000))

        eff_cap_d = bankroll * (max_bet_pct / 100.0)
        if max_bet_dollar > 0:
            eff_cap_d = min(eff_cap_d, max_bet_dollar)
        st.info(
            f"**Live Stake Limit:** Up to **${eff_cap_d:,.2f}** per game "
            f"(triggers only when **EV > {min_edge_pct:.1f}%**)."
        )

        with st.expander("📖 How to Tune Sliders (Punter's Guide)"):
            st.markdown(
                """
- **Bankroll ($1+):** Your total punting kitty. You can type `$1`, `$5`, `$20`, or `$1,000`.
- **Small Bankroll Tip ($1–$50):** At `2%` cap on `$5`, max stake is only `$0.10`. Lift **Max Bet Cap (%)** to **`15–25%`** (or hit the **`$5`** preset above) so your stakes land cleanly in the `$1–$5` range.
- **Kelly Multiplier (`0.05x–0.50x`):** Scales bet size to your edge. **`0.10x`** is the safe NRL sweet spot; **`0.20–0.25x`** is punchier; avoid `0.50x` unless you love big swings.
- **Max Bet Cap (%) & $ Cap:** Hard safety brakes so one bad referee call can't blow up your weekend.
- **Min EV% Filter:** Higher = fewer, stronger bets. **`2.0–3.0%`** for normal rounds, **`5.0%+`** for cherry-picking best value only.
                """
            )

        new_cfg = eng.sanitize_settings(
            {
                "bankroll": bankroll,
                "kelly_fraction": kelly_frac,
                "max_bet_pct": max_bet_pct,
                "max_bet_dollar": max_bet_dollar,
                "min_edge_pct": min_edge_pct,
                "current_round": current_round,
                "salary_cap": salary_cap,
            }
        )
        if new_cfg != state.get("settings"):
            state["settings"] = new_cfg
            _save()

        st.divider()
        st.download_button(
            "💾 Backup Session (JSON)",
            data=json.dumps(state, indent=2).encode("utf-8"),
            file_name=f"nrl_round{current_round}_backup.json",
            mime="application/json",
            width="stretch",
        )
        if st.button("🧹 Reset to Sample Round", width="stretch"):
            _fetch_remote_feed.clear()
            st.session_state.nrl_state = _load_latest_feed()
            _bump_editor()
            _bump_input_editors()
            _save()
            st.rerun()

    tab_in, tab_pred, tab_sc = st.tabs(
        ["📥 1. Weekly Input", "💰 2. Predictions & Bets", "🏆 3. Salary Cap Squad"]
    )

    # ================================================================== TAB 1: EASY WEEKLY INPUT
    with tab_in:
        st.subheader(f"Round {current_round} Teams, Odds & Players")

        # Compact Feed Status bar + Reload Latest Feed button
        feed_meta = state.get("feed_meta") or {}
        fs_col1, fs_col2 = st.columns([3.5, 1.2])
        with fs_col1:
            st.caption(
                f"**Feed Status:** Round {feed_meta.get('round', current_round)} · "
                f"Source: {feed_meta.get('source') or 'Built-in'} · "
                f"Updated: `{feed_meta.get('updated_at') or 'N/A'}`"
            )
        with fs_col2:
            if st.button("🔄 Reload Latest Feed", width="stretch"):
                _fetch_remote_feed.clear()
                reloaded = _load_latest_feed()
                # Preserve user's bankroll & risk settings while refreshing round/feed data
                reloaded["settings"] = eng.sanitize_settings(
                    {**cfg, "current_round": reloaded["settings"]["current_round"]}
                )
                st.session_state.nrl_state = reloaded
                _bump_editor()
                _bump_input_editors()
                _save()
                st.rerun()

        scout_notes = str(feed_meta.get("notes") or "").strip()
        if scout_notes:
            with st.expander("📝 Latest 2027 Scout Notes", expanded=False):
                st.write(scout_notes)

        st.write(
            "**Easiest way:** Edit the two tables below (click `+` at the bottom of a table to add rows) "
            "or upload a `.csv` / `.json` file — then click **Build Predictions & Optimal Fantasy Squad**."
        )

        # 1. Smart File Uploader (auto-detects Combined CSV, Matches CSV, Players CSV, or Agent JSON)
        up_file = st.file_uploader(
            "📂 Upload Matches, Players, Combined CSV, or Agent JSON (optional)",
            type=["csv", "json"],
            help="Upload a Matches-only CSV, Players-only CSV, Combined Weekly CSV, or a future Agent JSON feed.",
        )
        if up_file is not None:
            file_sig = f"{up_file.name}:{up_file.size}"
            if st.session_state.get("last_uploaded_sig") != file_sig:
                raw_text = up_file.getvalue().decode("utf-8", errors="replace")
                parsed_up = (
                    eng.parse_weekly_json(raw_text)
                    if up_file.name.lower().endswith(".json")
                    else eng.parse_weekly_csv(raw_text)
                )
                updated_parts = []
                if parsed_up["matches"]:
                    state["matches"] = parsed_up["matches"]
                    updated_parts.append(f"{len(parsed_up['matches'])} matches")
                if parsed_up["players"]:
                    state["player_pool"] = parsed_up["players"]
                    updated_parts.append(f"{len(parsed_up['players'])} players")
                if updated_parts:
                    state["weekly_csv"] = eng.export_weekly_csv(
                        state.get("matches") or [], state.get("player_pool") or []
                    )
                    if up_file.name.lower().endswith(".json"):
                        state["feed_meta"] = {
                            "round": parsed_up.get("round") or current_round,
                            "updated_at": parsed_up.get("updated_at") or "Uploaded JSON",
                            "source": parsed_up.get("source") or up_file.name,
                            "notes": parsed_up.get("notes") or "",
                            "origin": f"Uploaded ({up_file.name})",
                        }
                    st.session_state.last_uploaded_sig = file_sig
                    _bump_input_editors()
                    _save()
                    st.success(f"Loaded {' & '.join(updated_parts)} from `{up_file.name}`! Review below and hit Build.")
                else:
                    st.warning(f"No valid match or player rows found in `{up_file.name}`. Check column headers in the templates below.")

        # 2. Clean Interactive Tables (Matches + Players)
        in_ver = st.session_state.input_editor_ver
        st.markdown("#### 🏉 Matches & Odds")
        matches_rows = state.get("matches") or []
        df_matches_in = (
            pd.DataFrame(matches_rows)[["matchup", "market", "selection", "odds", "win_prob_pct"]]
            if matches_rows
            else pd.DataFrame(columns=["matchup", "market", "selection", "odds", "win_prob_pct"])
        )
        edited_matches = st.data_editor(
            df_matches_in,
            num_rows="dynamic",
            width="stretch",
            column_config={
                "matchup": st.column_config.TextColumn("Matchup (e.g. Panthers vs Storm)", required=True),
                "market": st.column_config.SelectboxColumn("Market", options=list(eng.MARKET_TYPES), default="H2H"),
                "selection": st.column_config.TextColumn("Selection (e.g. Panthers)", required=True),
                "odds": st.column_config.NumberColumn("Decimal Odds", min_value=1.01, step=0.05, format="%.2f"),
                "win_prob_pct": st.column_config.NumberColumn("Your Win %", min_value=1.0, max_value=99.0, step=1.0, format="%.1f%%"),
            },
            key=f"matches_input_editor_v{in_ver}",
        )

        st.markdown("#### 🏆 Fantasy Player Pool")
        player_rows = state.get("player_pool") or []
        p_cols = ["position", "player", "team", "price", "breakeven", "projected", "bye_rounds"]
        df_players_in = (
            pd.DataFrame(player_rows)[p_cols]
            if player_rows
            else pd.DataFrame(columns=p_cols)
        )
        edited_players = st.data_editor(
            df_players_in,
            num_rows="dynamic",
            width="stretch",
            column_config={
                "position": st.column_config.SelectboxColumn("Pos", options=list(eng.SC_POSITIONS), required=True),
                "player": st.column_config.TextColumn("Player", required=True),
                "team": st.column_config.SelectboxColumn("Team", options=list(eng.NRL_TEAMS)),
                "price": st.column_config.NumberColumn("Price ($)", min_value=0, step=10000, format="$%d"),
                "breakeven": st.column_config.NumberColumn("BE", step=1),
                "projected": st.column_config.NumberColumn("Proj Pts", min_value=0, step=1),
                "bye_rounds": st.column_config.TextColumn("Byes (e.g. 12,15)"),
            },
            key=f"players_input_editor_v{in_ver}",
        )

        c_run, c_dl = st.columns([2, 1])
        if c_run.button("⚡ Build Predictions & Optimal Fantasy Squad", type="primary", width="stretch"):
            clean_matches = []
            for r in edited_matches.to_dict(orient="records"):
                mu = str(r.get("matchup") or "").strip()
                sel = str(r.get("selection") or "").strip()
                if not mu or not sel:
                    continue
                clean_matches.append(
                    {
                        "matchup": mu,
                        "market": str(r.get("market") or "H2H").strip(),
                        "selection": sel,
                        "odds": eng._safe_float(r.get("odds"), 0.0),
                        "win_prob_pct": eng._safe_float(r.get("win_prob_pct"), 0.0),
                    }
                )
            clean_players = []
            for r in edited_players.to_dict(orient="records"):
                name = str(r.get("player") or "").strip()
                pos = str(r.get("position") or "").strip().upper()
                if not name or pos not in eng.SC_POSITIONS:
                    continue
                clean_players.append(
                    {
                        "position": pos,
                        "player": name,
                        "team": str(r.get("team") or "").strip(),
                        "price": max(0, eng._safe_int(r.get("price"), 0)),
                        "breakeven": eng._safe_int(r.get("breakeven"), 0),
                        "projected": max(0.0, eng._safe_float(r.get("projected"), 0.0)),
                        "bye_rounds": str(r.get("bye_rounds") or "").strip(),
                        "role": "",
                    }
                )
            state["matches"] = clean_matches
            state["player_pool"] = clean_players
            state["weekly_csv"] = eng.export_weekly_csv(clean_matches, clean_players)
            if clean_players:
                state["squad"] = eng.optimize_supercoach_team(
                    clean_players,
                    current_round=current_round,
                    salary_cap=salary_cap,
                )
                _bump_editor()
            _bump_input_editors()
            _save()
            st.success(
                f"Round {current_round} updated: {len(clean_matches)} matches scored & "
                f"{len(state['squad'])}-player Fantasy squad optimized!"
            )
            st.rerun()

        c_dl.download_button(
            "📄 Download Sample CSV Template",
            data=eng.SAMPLE_WEEKLY_CSV.encode("utf-8"),
            file_name="nrl_weekly_template.csv",
            mime="text/csv",
            width="stretch",
        )

        # 3. Advanced / Agent Feed Expander (Raw CSV or JSON paste + clean templates)
        with st.expander("🤖 Advanced: Raw CSV / Future Agent JSON Import & Templates"):
            st.caption(
                "Ready for automated weekly agents: upload or paste either a CSV (Matches, Players, or Combined) "
                "or a JSON payload with `{\"matches\": [...], \"players\": [...]}`."
            )
            sample_json_str = json.dumps(
                eng.parse_weekly_csv(eng.SAMPLE_WEEKLY_CSV), indent=2
            )
            t1, t2 = st.columns(2)
            t1.download_button(
                "📥 Download Agent JSON Template",
                data=sample_json_str.encode("utf-8"),
                file_name=f"nrl_round{current_round}_agent_template.json",
                mime="application/json",
                width="stretch",
            )
            matches_only_csv = "matchup,market,selection,odds,win_prob_pct\nPanthers vs Storm,H2H,Panthers,2.15,52.0\n"
            t2.download_button(
                "📥 Download Matches-Only CSV",
                data=matches_only_csv.encode("utf-8"),
                file_name="nrl_matches_template.csv",
                mime="text/csv",
                width="stretch",
            )
            raw_paste = st.text_area(
                "Paste Combined CSV or Agent JSON",
                value=state.get("weekly_csv", eng.SAMPLE_WEEKLY_CSV),
                height=180,
            )
            if st.button("📥 Load Pasted CSV / JSON into Tables", width="stretch"):
                stripped = (raw_paste or "").strip()
                parsed_p = (
                    eng.parse_weekly_json(stripped)
                    if stripped.startswith("{")
                    else eng.parse_weekly_csv(stripped)
                )
                if parsed_p["matches"]:
                    state["matches"] = parsed_p["matches"]
                if parsed_p["players"]:
                    state["player_pool"] = parsed_p["players"]
                state["weekly_csv"] = eng.export_weekly_csv(
                    state.get("matches") or [], state.get("player_pool") or []
                )
                _bump_input_editors()
                _save()
                st.success(f"Imported {len(parsed_p['matches'])} matches & {len(parsed_p['players'])} players into the tables above.")
                st.rerun()

    # ================================================================== TAB 2: PREDICTIONS & BET TRACKER
    with tab_pred:
        st.subheader(f"Round {current_round} Auto-Predictions (0.10x Kelly)")
        preds = eng.build_weekly_predictions(
            state.get("matches") or [],
            bankroll=bankroll,
            kelly_fraction=kelly_frac,
            max_bet_pct=max_bet_pct,
            max_bet_dollar=max_bet_dollar if max_bet_dollar > 0 else None,
            min_edge_pct=min_edge_pct,
        )

        if preds:
            df_pred = pd.DataFrame(preds)
            st.dataframe(df_pred, width="stretch", hide_index=True)

            plus_ev = [p for p in preds if p["call"] == "+EV BET"]
            if plus_ev and st.button(f"➕ Log All {len(plus_ev)} +EV Plays to Bet Slate", type="primary", width="stretch"):
                for p in plus_ev:
                    state["bets"].append(
                        {
                            "id": eng.new_bet_id(),
                            "round": current_round,
                            "matchup": p["matchup"],
                            "market": p["market"],
                            "selection": p["selection"],
                            "odds": p["odds"],
                            "win_prob_pct": p["win_prob_pct"],
                            "edge_pct": p["edge_pct"],
                            "ev_pct": p["ev_pct"],
                            "stake": p["rec_stake"],
                            "status": "Pending",
                        }
                    )
                _save()
                st.success(f"Logged {len(plus_ev)} +EV plays to your Round {current_round} slate.")
                st.rerun()
        else:
            st.info("Add `MATCH` rows in Tab 1 (Weekly Input) to see ranked +EV predictions here.")

        st.divider()
        st.subheader("Bet Slate & P&L")
        bets = state.get("bets") or []
        summary = eng.summarize_bets(bets)
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Slate Bets", summary["total_bets"], f"{summary['pending_count']} pending", delta_color="off")
        s2.metric("Realized P&L", f"${summary['realized_pnl']:+,.2f}", f"ROI {summary['roi_pct']:+.1f}%", delta_color="off")
        s3.metric("Hit Rate", f"{summary['hit_rate_pct']:.1f}%", f"{summary['won_count']}W-{summary['lost_count']}L", delta_color="off")
        s4.metric("Pending Exposure", f"${summary['pending_exposure']:,.2f}")

        if bets:
            df_bets = pd.DataFrame(bets)
            df_bets["pnl"] = [eng.settle_bet_pnl(r["stake"], r["odds"], r["status"]) for r in bets]
            st.dataframe(df_bets, width="stretch", hide_index=True)

            q1, q2, q3 = st.columns([2.5, 1.2, 1.3])
            id_to_bet = {b.get("id", f"idx_{i}"): b for i, b in enumerate(bets)}
            sel_id = q1.selectbox(
                "Settle Bet",
                list(id_to_bet.keys()),
                format_func=lambda bid: f"{id_to_bet[bid]['matchup']} — {id_to_bet[bid]['selection']} @ {id_to_bet[bid]['odds']} (${id_to_bet[bid]['stake']:.2f}) [{id_to_bet[bid]['status']}]",
            )
            cur_st = id_to_bet[sel_id].get("status", "Pending")
            new_st = q2.selectbox("Status", eng.BET_STATUSES, index=eng.BET_STATUSES.index(cur_st) if cur_st in eng.BET_STATUSES else 0)
            if q3.button("Update Status", width="stretch"):
                id_to_bet[sel_id]["status"] = new_st
                _save()
                st.rerun()

            b_exp, b_clr = st.columns([1.5, 1])
            b_exp.download_button(
                "📥 Export Bet Slate CSV",
                data=df_bets.to_csv(index=False).encode("utf-8"),
                file_name=f"nrl_bet_slate_r{current_round}.csv",
                mime="text/csv",
                width="stretch",
            )
            if b_clr.button("🗑️ Clear Bet Slate", width="stretch"):
                state["bets"] = []
                _save()
                st.rerun()

    # ================================================================== TAB 3: SUPERCOACH TEAM
    with tab_sc:
        squad = state.get("squad") or []
        sc_sum = eng.summarize_squad(squad, current_round=current_round, salary_cap=salary_cap)

        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Squad Value", f"${sc_sum['total_value']:,}", f"{sc_sum['player_count']} players", delta_color="off")
        k2.metric("Cap Remaining", f"${sc_sum['cap_remaining']:,}", "Legal" if sc_sum["cap_remaining"] >= 0 else "OVER CAP!", delta_color="off")
        k3.metric(f"Proj Round {current_round} Pts", f"{sc_sum['projected_points']:.1f}", sc_sum["captain_note"], delta_color="off")
        k4.metric("Bye Coverage", f"{sc_sum['playing_count']} Playing", f"{sc_sum['bye_count']} on bye · {sc_sum['price_risers_count']} risers", delta_color="off")

        pos_str = " · ".join(f"**{p}**: {cnt}" for p, cnt in sc_sum["position_counts"].items())
        st.caption(f"Position Split: {pos_str}")

        df_sq = pd.DataFrame(squad) if squad else pd.DataFrame(
            columns=["position", "player", "team", "price", "breakeven", "projected", "bye_rounds", "role"]
        )
        edited_df = st.data_editor(
            df_sq,
            num_rows="dynamic",
            width="stretch",
            column_config={
                "position": st.column_config.SelectboxColumn("Pos", options=list(eng.SC_POSITIONS), required=True),
                "player": st.column_config.TextColumn("Player", required=True),
                "team": st.column_config.SelectboxColumn("Team", options=list(eng.NRL_TEAMS)),
                "price": st.column_config.NumberColumn("Price ($)", min_value=0, step=10000, format="$%d"),
                "breakeven": st.column_config.NumberColumn("BE", step=1),
                "projected": st.column_config.NumberColumn("Proj", min_value=0, step=1),
                "bye_rounds": st.column_config.TextColumn("Byes (e.g. 12,15)"),
                "role": st.column_config.SelectboxColumn("C/VC", options=["", "C", "VC"]),
            },
            key=f"sc_squad_editor_v{st.session_state.sc_editor_ver}",
        )

        act1, act2, act3 = st.columns(3)
        if act1.button("💾 Save Squad Tweaks", type="primary", width="stretch"):
            cleaned = []
            for r in edited_df.to_dict(orient="records"):
                name = str(r.get("player") or "").strip()
                if not name:
                    continue
                cleaned.append(
                    {
                        "position": str(r.get("position") or "CTR").strip().upper(),
                        "player": name,
                        "team": str(r.get("team") or "").strip(),
                        "price": max(0, eng._safe_int(r.get("price"), 0)),
                        "breakeven": eng._safe_int(r.get("breakeven"), 0),
                        "projected": max(0.0, eng._safe_float(r.get("projected"), 0.0)),
                        "bye_rounds": str(r.get("bye_rounds") or "").strip(),
                        "role": str(r.get("role") or "").strip().upper(),
                    }
                )
            state["squad"] = cleaned
            _bump_editor()
            _save()
            st.success(f"Saved {len(cleaned)} players.")
            st.rerun()

        if act2.button("🗑️ Clear Squad", width="stretch"):
            state["squad"] = []
            _bump_editor()
            _save()
            st.rerun()

        act3.download_button(
            "📥 Export Saved Squad CSV",
            data=df_sq.to_csv(index=False).encode("utf-8"),
            file_name=f"fantasy_nrl_squad_r{current_round}.csv",
            mime="text/csv",
            width="stretch",
        )

    st.divider()
    st.caption(
        "Independent simulation and analytics tool — not affiliated with, endorsed by, or connected to the NRL or any official fantasy competition."
    )


if __name__ == "__main__":
    main()
