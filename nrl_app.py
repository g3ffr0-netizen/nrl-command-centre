#!/usr/bin/env python3
"""Apex NRL Weekly Command Centre — One Simple Weekly Input -> Predictions + SuperCoach Team."""

from __future__ import annotations

import json
import os
import re

import pandas as pd
import streamlit as st

import nrl_supercoach_engine as eng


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


def _init_state() -> None:
    if "nrl_state" not in st.session_state:
        st.session_state.nrl_state = (
            eng.default_workspace_state(include_sample_squad=True)
            if _is_cloud_env()
            else eng.load_workspace_state()
        )
    if "sc_editor_ver" not in st.session_state:
        st.session_state.sc_editor_ver = 0


def _save() -> None:
    if _is_cloud_env():
        return
    try:
        eng.save_workspace_state(st.session_state.nrl_state)
    except OSError as exc:
        st.warning(f"Could not save locally: {exc}")


def _bump_editor() -> None:
    st.session_state.sc_editor_ver = int(st.session_state.get("sc_editor_ver", 0)) + 1


def main() -> None:
    st.set_page_config(page_title="NRL Weekly Command Centre", page_icon="🏉", layout="wide")
    _init_state()
    state = st.session_state.nrl_state
    cfg = eng.sanitize_settings(state.get("settings") or {})

    st.title("🏉 NRL Weekly Command Centre")
    st.caption("One simple Weekly CSV → Auto +EV Predictions (0.10x Kelly) & Optimal SuperCoach NRL Team")

    # ------------------------------------------------------------------ Sidebar
    with st.sidebar:
        st.header("Round & Bankroll")
        current_round = int(st.number_input("NRL Round", min_value=1, max_value=27, value=int(cfg["current_round"]), step=1))
        bankroll = float(st.number_input("Bankroll ($)", min_value=10.0, value=float(cfg["bankroll"]), step=100.0))
        kelly_frac = float(st.slider("Kelly Multiplier", min_value=0.05, max_value=0.50, value=float(cfg["kelly_fraction"]), step=0.05))
        max_bet_pct = float(st.slider("Max Bet Cap (%)", min_value=0.5, max_value=10.0, value=float(cfg["max_bet_pct"]), step=0.5))
        max_bet_dollar = float(st.number_input("Optional $ Cap (0 = off)", min_value=0.0, value=float(cfg["max_bet_dollar"]), step=10.0))
        min_edge_pct = float(st.slider("Min EV% Filter", min_value=0.0, max_value=15.0, value=float(cfg["min_edge_pct"]), step=0.5))
        salary_cap = int(st.number_input("SuperCoach Cap ($)", min_value=1_000_000, max_value=20_000_000, value=int(cfg["salary_cap"]), step=100_000))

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
            st.session_state.nrl_state = eng.default_workspace_state(include_sample_squad=True)
            _bump_editor()
            _save()
            st.rerun()

    tab_in, tab_pred, tab_sc = st.tabs(
        ["📥 1. Weekly Input", "💰 2. Predictions & Bets", "🏆 3. SuperCoach Team"]
    )

    # ================================================================== TAB 1: ONE SIMPLE WEEKLY INPUT
    with tab_in:
        st.subheader(f"Round {current_round} Weekly Data Input")
        st.write("Upload or paste **one CSV** with `MATCH` rows (odds & win %) and `PLAYER` rows (price, breakeven, projected, byes). Hit the button below to generate both your **+EV Predictions** and your **Optimal SuperCoach Team**.")

        up_csv = st.file_uploader("Upload Weekly CSV (optional)", type=["csv"])
        if up_csv is not None:
            state["weekly_csv"] = up_csv.getvalue().decode("utf-8", errors="replace")

        raw_csv = st.text_area(
            "Weekly CSV Data (Matches + Players)",
            value=state.get("weekly_csv", eng.SAMPLE_WEEKLY_CSV),
            height=260,
        )

        c_run, c_dl = st.columns([2, 1])
        if c_run.button("⚡ Build Predictions & Optimal SuperCoach Team", type="primary", width="stretch"):
            parsed = eng.parse_weekly_csv(raw_csv)
            state["weekly_csv"] = raw_csv
            state["matches"] = parsed["matches"]
            if parsed["players"]:
                state["squad"] = eng.optimize_supercoach_team(
                    parsed["players"],
                    current_round=current_round,
                    salary_cap=salary_cap,
                )
                _bump_editor()
            _save()
            st.success(
                f"Round {current_round} updated: {len(parsed['matches'])} matches scored & "
                f"{len(state['squad'])}-player SuperCoach squad optimized!"
            )
            st.rerun()

        c_dl.download_button(
            "📄 Download Sample CSV Template",
            data=eng.SAMPLE_WEEKLY_CSV.encode("utf-8"),
            file_name="nrl_weekly_template.csv",
            mime="text/csv",
            width="stretch",
        )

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
            file_name=f"supercoach_nrl_squad_r{current_round}.csv",
            mime="text/csv",
            width="stretch",
        )


if __name__ == "__main__":
    main()
