"""Pure-Python NRL Betting (0.10x Kelly) and SuperCoach NRL Weekly Engine.

UI-agnostic and resilient to missing, empty, NaN/Inf, or division-by-zero inputs.
Supports a single unified Weekly CSV input that drives both +EV match predictions
and an auto-optimized SuperCoach NRL squad with automatic C/VC selection.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

MARKET_TYPES = (
    "H2H",
    "Line / Handicap",
    "Total Points",
    "Anytime Try Scorer",
    "First Try Scorer",
    "Same Game Multi",
    "Other",
)

BET_STATUSES = ("Pending", "Won", "Lost", "Void")

SC_POSITIONS = ("HOK", "FRF", "2RF", "HLF", "CTR", "FLB")

# Standard starting-14 slot targets for auto-building a balanced SuperCoach squad
SC_SLOT_LIMITS: Dict[str, int] = {
    "HOK": 1,
    "FRF": 2,
    "2RF": 3,
    "HLF": 2,
    "CTR": 4,
    "FLB": 2,
}

NRL_TEAMS = (
    "Bears",
    "Broncos",
    "Bulldogs",
    "Cowboys",
    "Dolphins",
    "Dragons",
    "Eels",
    "Knights",
    "Panthers",
    "Rabbitohs",
    "Raiders",
    "Roosters",
    "Sea Eagles",
    "Sharks",
    "Storm",
    "Tigers",
    "Titans",
    "Warriors",
)

_TEAM_ALIASES: Dict[str, str] = {
    **{t.lower(): t for t in NRL_TEAMS},
    "perth bears": "Bears",
    "wests tigers": "Tigers",
    "manly sea eagles": "Sea Eagles",
    "manly": "Sea Eagles",
    "manly warringah sea eagles": "Sea Eagles",
    "st george illawarra dragons": "Dragons",
    "new zealand warriors": "Warriors",
    "brisbane broncos": "Broncos",
    "canterbury bulldogs": "Bulldogs",
    "north queensland cowboys": "Cowboys",
    "parramatta eels": "Eels",
    "newcastle knights": "Knights",
    "penrith panthers": "Panthers",
    "south sydney rabbitohs": "Rabbitohs",
    "canberra raiders": "Raiders",
    "sydney roosters": "Roosters",
    "cronulla sharks": "Sharks",
    "melbourne storm": "Storm",
    "gold coast titans": "Titans",
}


def normalize_team_name(raw: Any) -> str:
    """Normalize team aliases (e.g. 'Perth Bears' -> 'Bears', 'Wests Tigers' -> 'Tigers')."""
    text = str(raw or "").strip()
    if not text:
        return ""
    return _TEAM_ALIASES.get(text.lower(), text)

DEFAULT_SALARY_CAP = 11_700_000
DEFAULT_STATE_FILE = Path(__file__).resolve().parent / ".nrl_supercoach_state.json"

SAMPLE_SC_SQUAD: List[Dict[str, Any]] = [
    {"position": "HOK", "player": "Harry Grant", "team": "Storm", "price": 740000, "breakeven": 62, "projected": 74, "bye_rounds": "12,15", "role": ""},
    {"position": "FRF", "player": "Payne Haas", "team": "Broncos", "price": 780000, "breakeven": 68, "projected": 78, "bye_rounds": "12,18", "role": "VC"},
    {"position": "FRF", "player": "Addin Fonua-Blake", "team": "Sharks", "price": 690000, "breakeven": 59, "projected": 66, "bye_rounds": "13,16", "role": ""},
    {"position": "2RF", "player": "Isaah Yeo", "team": "Panthers", "price": 710000, "breakeven": 60, "projected": 70, "bye_rounds": "12,15", "role": ""},
    {"position": "2RF", "player": "Angus Crichton", "team": "Roosters", "price": 730000, "breakeven": 65, "projected": 72, "bye_rounds": "13,17", "role": ""},
    {"position": "2RF", "player": "Eliesa Katoa", "team": "Storm", "price": 660000, "breakeven": 54, "projected": 68, "bye_rounds": "12,15", "role": ""},
    {"position": "HLF", "player": "Nathan Cleary", "team": "Panthers", "price": 860000, "breakeven": 76, "projected": 88, "bye_rounds": "12,15", "role": "C"},
    {"position": "HLF", "player": "Nicho Hynes", "team": "Sharks", "price": 760000, "breakeven": 70, "projected": 75, "bye_rounds": "13,16", "role": ""},
    {"position": "CTR", "player": "Stephen Crichton", "team": "Bulldogs", "price": 640000, "breakeven": 52, "projected": 63, "bye_rounds": "14,17", "role": ""},
    {"position": "CTR", "player": "Herbie Farnworth", "team": "Dolphins", "price": 650000, "breakeven": 55, "projected": 64, "bye_rounds": "13,18", "role": ""},
    {"position": "CTR", "player": "Valentine Holmes", "team": "Dragons", "price": 610000, "breakeven": 49, "projected": 58, "bye_rounds": "14,16", "role": ""},
    {"position": "CTR", "player": "Bradman Best", "team": "Knights", "price": 590000, "breakeven": 46, "projected": 57, "bye_rounds": "12,17", "role": ""},
    {"position": "FLB", "player": "Kalyn Ponga", "team": "Knights", "price": 790000, "breakeven": 64, "projected": 80, "bye_rounds": "12,17", "role": ""},
    {"position": "FLB", "player": "Scott Drinkwater", "team": "Cowboys", "price": 720000, "breakeven": 58, "projected": 71, "bye_rounds": "13,16", "role": ""},
]

SAMPLE_WEEKLY_CSV = """type,matchup,market,selection,odds,win_prob_pct,position,player,team,price,breakeven,projected,bye_rounds
MATCH,Panthers vs Storm,H2H,Panthers,2.15,52.0,,,,,,,
MATCH,Broncos vs Roosters,Line / Handicap,Broncos -3.5,1.95,55.0,,,,,,,
MATCH,Sharks vs Knights,Anytime Try Scorer,Kalyn Ponga ATS,2.80,40.0,,,,,,,
MATCH,Cowboys vs Dolphins,H2H,Dolphins,2.40,40.0,,,,,,,
PLAYER,,,,,,HOK,Harry Grant,Storm,740000,62,74,"12,15"
PLAYER,,,,,,HOK,Apisai Koroisau,Tigers,620000,55,63,"13,16"
PLAYER,,,,,,FRF,Payne Haas,Broncos,780000,68,78,"12,18"
PLAYER,,,,,,FRF,Addin Fonua-Blake,Sharks,690000,59,66,"13,16"
PLAYER,,,,,,FRF,Terrell May,Tigers,610000,50,64,"13,16"
PLAYER,,,,,,2RF,Isaah Yeo,Panthers,710000,60,70,"12,15"
PLAYER,,,,,,2RF,Angus Crichton,Roosters,730000,65,72,"13,17"
PLAYER,,,,,,2RF,Eliesa Katoa,Storm,660000,54,68,"12,15"
PLAYER,,,,,,2RF,David Fifita,Titans,680000,61,65,"14,17"
PLAYER,,,,,,HLF,Nathan Cleary,Panthers,860000,76,88,"12,15"
PLAYER,,,,,,HLF,Nicho Hynes,Sharks,760000,70,75,"13,16"
PLAYER,,,,,,HLF,Jahrome Hughes,Storm,790000,69,77,"12,15"
PLAYER,,,,,,CTR,Stephen Crichton,Bulldogs,640000,52,63,"14,17"
PLAYER,,,,,,CTR,Herbie Farnworth,Dolphins,650000,55,64,"13,18"
PLAYER,,,,,,CTR,Valentine Holmes,Dragons,610000,49,58,"14,16"
PLAYER,,,,,,CTR,Bradman Best,Knights,590000,46,57,"12,17"
PLAYER,,,,,,CTR,Zac Lomax,Eels,670000,58,62,"13,17"
PLAYER,,,,,,FLB,Kalyn Ponga,Knights,790000,64,80,"12,17"
PLAYER,,,,,,FLB,Scott Drinkwater,Cowboys,720000,58,71,"13,16"
PLAYER,,,,,,FLB,Reece Walsh,Broncos,750000,66,73,"12,18"
"""


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value is None or isinstance(value, bool):
        return default
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def _safe_int(value: Any, default: int = 0) -> int:
    return int(round(_safe_float(value, float(default))))


def _floor_cents(val: float) -> float:
    return math.floor(max(0.0, val) * 100.0 + 1e-9) / 100.0


def new_bet_id() -> str:
    return f"B-{uuid.uuid4().hex[:8]}"


def parse_bye_rounds(raw: Any) -> set[int]:
    """Parse comma/space-separated bye rounds (e.g. '12, 15' or [12, 15]) into a set of ints."""
    if raw is None:
        return set()
    if isinstance(raw, (list, tuple, set)):
        out = set()
        for item in raw:
            n = _safe_int(item, -1)
            if 1 <= n <= 27:
                out.add(n)
        return out
    out = set()
    for tok in str(raw).replace(";", ",").replace(" ", ",").split(","):
        tok = tok.strip()
        if tok.isdigit():
            n = int(tok)
            if 1 <= n <= 27:
                out.add(n)
    return out


# ---------------------------------------------------------------------------
# 1. Unified Weekly Input Parser
# ---------------------------------------------------------------------------

def parse_weekly_csv(raw_csv: str) -> Dict[str, List[Dict[str, Any]]]:
    """Parse one simple Weekly CSV containing MATCH and/or PLAYER rows."""
    matches: List[Dict[str, Any]] = []
    players: List[Dict[str, Any]] = []
    text = (raw_csv or "").strip()
    if not text:
        return {"matches": matches, "players": players}

    reader = csv.DictReader(io.StringIO(text))
    for row in reader:
        if not row:
            continue
        norm = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        rtype = norm.get("type", "").upper()
        if not rtype:
            if norm.get("player"):
                rtype = "PLAYER"
            elif norm.get("matchup") or norm.get("selection"):
                rtype = "MATCH"

        if rtype == "MATCH":
            matchup = norm.get("matchup", "")
            selection = norm.get("selection", "")
            if not matchup or not selection:
                continue
            matches.append(
                {
                    "matchup": matchup,
                    "market": norm.get("market") or "H2H",
                    "selection": selection,
                    "odds": _safe_float(norm.get("odds"), 0.0),
                    "win_prob_pct": _safe_float(norm.get("win_prob_pct"), 0.0),
                }
            )
        elif rtype == "PLAYER":
            name = norm.get("player", "")
            pos = norm.get("position", "").upper()
            if not name or pos not in SC_POSITIONS:
                continue
            players.append(
                {
                    "position": pos,
                    "player": name,
                    "team": normalize_team_name(norm.get("team", "")),
                    "price": max(0, _safe_int(norm.get("price"), 0)),
                    "breakeven": _safe_int(norm.get("breakeven"), 0),
                    "projected": max(0.0, _safe_float(norm.get("projected"), 0.0)),
                    "bye_rounds": norm.get("bye_rounds", ""),
                    "role": "",
                }
            )
    return {"matches": matches, "players": players}


def parse_weekly_json(raw_json: str) -> Dict[str, Any]:
    """Parse an agent-ready JSON payload {'matches': [...], 'players': [...]} plus optional metadata."""
    empty: Dict[str, Any] = {
        "matches": [],
        "players": [],
        "round": None,
        "updated_at": "",
        "source": "",
        "notes": "",
    }
    text = (raw_json or "").strip()
    if not text:
        return empty
    try:
        data = json.loads(text)
    except Exception:
        return empty
    if not isinstance(data, dict):
        return empty

    matches: List[Dict[str, Any]] = []
    players: List[Dict[str, Any]] = []

    for row in data.get("matches") or []:
        if not isinstance(row, dict):
            continue
        matchup = str(row.get("matchup") or "").strip()
        selection = str(row.get("selection") or "").strip()
        if not matchup or not selection:
            continue
        matches.append(
            {
                "matchup": matchup,
                "market": str(row.get("market") or "H2H").strip(),
                "selection": selection,
                "odds": _safe_float(row.get("odds"), 0.0),
                "win_prob_pct": _safe_float(row.get("win_prob_pct"), 0.0),
            }
        )

    for row in data.get("players") or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("player") or "").strip()
        pos = str(row.get("position") or "").strip().upper()
        if not name or pos not in SC_POSITIONS:
            continue
        players.append(
            {
                "position": pos,
                "player": name,
                "team": normalize_team_name(row.get("team")),
                "price": max(0, _safe_int(row.get("price"), 0)),
                "breakeven": _safe_int(row.get("breakeven"), 0),
                "projected": max(0.0, _safe_float(row.get("projected"), 0.0)),
                "bye_rounds": str(row.get("bye_rounds") or "").strip(),
                "role": "",
            }
        )

    raw_round = data.get("round")
    round_num: Optional[int] = None
    if raw_round is not None and not isinstance(raw_round, bool):
        r_val = _safe_int(raw_round, -1)
        if 1 <= r_val <= 27:
            round_num = r_val

    return {
        "matches": matches,
        "players": players,
        "round": round_num,
        "updated_at": str(data.get("updated_at") or "").strip(),
        "source": str(data.get("source") or "").strip(),
        "notes": str(data.get("notes") or "").strip(),
    }


def export_weekly_csv(
    matches: Sequence[Dict[str, Any]],
    players: Sequence[Dict[str, Any]],
) -> str:
    """Serialize matches and players back into the standard unified Weekly CSV format."""
    buf = io.StringIO()
    cols = [
        "type", "matchup", "market", "selection", "odds", "win_prob_pct",
        "position", "player", "team", "price", "breakeven", "projected", "bye_rounds",
    ]
    writer = csv.DictWriter(buf, fieldnames=cols)
    writer.writeheader()
    for m in matches:
        matchup = str(m.get("matchup") or "").strip()
        selection = str(m.get("selection") or "").strip()
        if not matchup or not selection:
            continue
        writer.writerow(
            {
                "type": "MATCH",
                "matchup": matchup,
                "market": str(m.get("market") or "H2H").strip(),
                "selection": selection,
                "odds": _safe_float(m.get("odds"), 0.0),
                "win_prob_pct": _safe_float(m.get("win_prob_pct"), 0.0),
            }
        )
    for p in players:
        name = str(p.get("player") or "").strip()
        pos = str(p.get("position") or "").strip().upper()
        if not name or pos not in SC_POSITIONS:
            continue
        writer.writerow(
            {
                "type": "PLAYER",
                "position": pos,
                "player": name,
                "team": str(p.get("team") or "").strip(),
                "price": max(0, _safe_int(p.get("price"), 0)),
                "breakeven": _safe_int(p.get("breakeven"), 0),
                "projected": max(0.0, _safe_float(p.get("projected"), 0.0)),
                "bye_rounds": str(p.get("bye_rounds") or "").strip(),
            }
        )
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 2. NRL Betting Calculator & Weekly Predictions
# ---------------------------------------------------------------------------

def calculate_bet_metrics(
    decimal_odds: Any,
    win_prob_pct: Any,
    *,
    bankroll: Any = 1000.0,
    kelly_fraction: Any = 0.10,
    max_bet_pct: Any = 2.0,
    max_bet_dollar: Any = None,
    min_edge_pct: Any = 0.0,
    stake_override: Any = None,
) -> Dict[str, Any]:
    """Compute implied probability, fair odds, Edge%, EV%, and capped fractional Kelly stake.

    Returns $0.00 recommended and final stake on invalid inputs or when EV% <= min_edge_pct.
    """
    odds = _safe_float(decimal_odds, float("nan"))
    prob_pct = _safe_float(win_prob_pct, float("nan"))
    bank = max(0.0, _safe_float(bankroll, 0.0))
    k_frac = max(0.0, _safe_float(kelly_fraction, 0.10))
    cap_pct = max(0.0, _safe_float(max_bet_pct, 2.0))
    min_ev = _safe_float(min_edge_pct, 0.0)
    cap_dollar = _safe_float(max_bet_dollar, float("nan")) if max_bet_dollar is not None else float("nan")
    override = max(0.0, _safe_float(stake_override, 0.0)) if stake_override is not None else 0.0

    invalid_res = {
        "valid": False,
        "implied_prob_pct": 0.0,
        "fair_odds": 0.0,
        "edge_pct": 0.0,
        "ev_pct": 0.0,
        "full_kelly_pct": 0.0,
        "rec_stake_pct": 0.0,
        "rec_stake": 0.0,
        "final_stake": 0.0,
        "capped": False,
        "is_plus_ev": False,
    }
    if not (math.isfinite(odds) and odds > 1.0 and math.isfinite(prob_pct) and 0.0 < prob_pct < 100.0):
        return invalid_res

    p = prob_pct / 100.0
    implied_p = 1.0 / odds
    implied_prob_pct = implied_p * 100.0
    fair_odds = 1.0 / p
    edge_pct = round((p - implied_p) * 100.0, 2)
    ev_pct = round(((p * odds) - 1.0) * 100.0, 2)

    b = odds - 1.0
    full_kelly = max(0.0, ((b * p) - (1.0 - p)) / b) if b > 1e-9 else 0.0
    is_plus_ev = ev_pct > round(min_ev, 2) and edge_pct > 0.0

    eff_max_dollar = bank * (cap_pct / 100.0)
    if math.isfinite(cap_dollar) and cap_dollar > 0.0:
        eff_max_dollar = min(eff_max_dollar, cap_dollar)

    rec_stake = 0.0
    rec_stake_pct = 0.0
    capped = False
    if is_plus_ev and bank > 0.0 and k_frac > 0.0:
        raw_dollar = bank * (full_kelly * k_frac)
        if raw_dollar > eff_max_dollar:
            rec_stake = _floor_cents(eff_max_dollar)
            capped = True
        else:
            rec_stake = _floor_cents(raw_dollar)
        rec_stake_pct = (rec_stake / bank) * 100.0 if bank > 0.0 else 0.0

    if override > 0.0:
        final_stake = _floor_cents(min(override, eff_max_dollar) if eff_max_dollar > 0.0 else override)
    else:
        final_stake = rec_stake

    return {
        "valid": True,
        "implied_prob_pct": round(implied_prob_pct, 2),
        "fair_odds": round(fair_odds, 2),
        "edge_pct": edge_pct,
        "ev_pct": ev_pct,
        "full_kelly_pct": round(full_kelly * 100.0, 2),
        "rec_stake_pct": round(rec_stake_pct, 2),
        "rec_stake": rec_stake,
        "final_stake": final_stake,
        "capped": capped,
        "is_plus_ev": is_plus_ev,
    }


def build_weekly_predictions(
    matches: Sequence[Dict[str, Any]],
    *,
    bankroll: float = 1000.0,
    kelly_fraction: float = 0.10,
    max_bet_pct: float = 2.0,
    max_bet_dollar: Optional[float] = None,
    min_edge_pct: float = 2.0,
) -> List[Dict[str, Any]]:
    """Score a weekly list of matches and rank by EV% descending."""
    scored: List[Dict[str, Any]] = []
    for m in matches:
        calc = calculate_bet_metrics(
            m.get("odds"),
            m.get("win_prob_pct"),
            bankroll=bankroll,
            kelly_fraction=kelly_fraction,
            max_bet_pct=max_bet_pct,
            max_bet_dollar=max_bet_dollar,
            min_edge_pct=min_edge_pct,
        )
        scored.append(
            {
                "matchup": str(m.get("matchup") or "").strip(),
                "market": str(m.get("market") or "H2H").strip(),
                "selection": str(m.get("selection") or "").strip(),
                "odds": _safe_float(m.get("odds"), 0.0),
                "win_prob_pct": _safe_float(m.get("win_prob_pct"), 0.0),
                "fair_odds": calc["fair_odds"],
                "edge_pct": calc["edge_pct"],
                "ev_pct": calc["ev_pct"],
                "rec_stake": calc["rec_stake"],
                "call": "+EV BET" if calc["is_plus_ev"] else "PASS",
            }
        )
    scored.sort(key=lambda r: (r["call"] == "+EV BET", r["ev_pct"]), reverse=True)
    return scored


def settle_bet_pnl(stake: Any, decimal_odds: Any, status: str) -> float:
    """Return realized profit/loss for a bet row."""
    st_val = max(0.0, _safe_float(stake, 0.0))
    odds = _safe_float(decimal_odds, 0.0)
    norm_status = str(status or "Pending").strip().title()
    if norm_status == "Won" and odds > 1.0:
        return round(st_val * (odds - 1.0), 2)
    if norm_status == "Lost":
        return round(-st_val, 2)
    return 0.0


def summarize_bets(bets: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarize a round/slate of bets: realized P&L, ROI%, hit rate, pending exposure."""
    realized_pnl = 0.0
    settled_stake = 0.0
    pending_exposure = 0.0
    won = lost = void = pending = 0
    ev_vals: List[float] = []

    for row in bets:
        st_val = max(0.0, _safe_float(row.get("stake"), 0.0))
        odds = _safe_float(row.get("odds"), 0.0)
        status = str(row.get("status") or "Pending").strip().title()
        ev_v = _safe_float(row.get("ev_pct"), float("nan"))
        if math.isfinite(ev_v):
            ev_vals.append(ev_v)

        if status == "Won":
            won += 1
            settled_stake += st_val
            realized_pnl += settle_bet_pnl(st_val, odds, status)
        elif status == "Lost":
            lost += 1
            settled_stake += st_val
            realized_pnl += settle_bet_pnl(st_val, odds, status)
        elif status == "Void":
            void += 1
        else:
            pending += 1
            pending_exposure += st_val

    decided = won + lost
    roi_pct = (realized_pnl / settled_stake) * 100.0 if settled_stake > 0.0 else 0.0
    hit_rate_pct = (won / decided) * 100.0 if decided > 0 else 0.0
    avg_ev_pct = (sum(ev_vals) / len(ev_vals)) if ev_vals else 0.0

    return {
        "total_bets": len(bets),
        "won_count": won,
        "lost_count": lost,
        "void_count": void,
        "pending_count": pending,
        "settled_stake": round(settled_stake, 2),
        "pending_exposure": round(pending_exposure, 2),
        "realized_pnl": round(realized_pnl, 2),
        "roi_pct": round(roi_pct, 2),
        "hit_rate_pct": round(hit_rate_pct, 1),
        "avg_ev_pct": round(avg_ev_pct, 2),
    }


# ---------------------------------------------------------------------------
# 3. SuperCoach NRL Optimizer & Round Planner
# ---------------------------------------------------------------------------

def optimize_supercoach_team(
    players: Sequence[Dict[str, Any]],
    *,
    current_round: int = 1,
    salary_cap: int = DEFAULT_SALARY_CAP,
) -> List[Dict[str, Any]]:
    """Auto-build the highest-projected legal SuperCoach squad under the salary cap.

    Fills SC_SLOT_LIMITS (1 HOK, 2 FRF, 3 2RF, 2 HLF, 4 CTR, 2 FLB), preferring active
    non-bye players, then automatically assigns Captain (C) and Vice-Captain (VC).
    """
    cur_rnd = max(1, _safe_int(current_round, 1))
    cap = max(0, _safe_int(salary_cap, DEFAULT_SALARY_CAP))

    by_pos: Dict[str, List[Dict[str, Any]]] = {p: [] for p in SC_POSITIONS}
    seen_names: set[str] = set()
    for row in players:
        name = str(row.get("player") or "").strip()
        pos = str(row.get("position") or "").strip().upper()
        if not name or pos not in by_pos or name.lower() in seen_names:
            continue
        seen_names.add(name.lower())
        item = {
            "position": pos,
            "player": name,
            "team": str(row.get("team") or "").strip(),
            "price": max(0, _safe_int(row.get("price"), 0)),
            "breakeven": _safe_int(row.get("breakeven"), 0),
            "projected": max(0.0, _safe_float(row.get("projected"), 0.0)),
            "bye_rounds": str(row.get("bye_rounds") or "").strip(),
            "role": "",
        }
        by_pos[pos].append(item)

    # Sort each position: active (not on bye) first, then highest projected, then lowest price
    for pos in SC_POSITIONS:
        by_pos[pos].sort(
            key=lambda r: (
                0 if cur_rnd not in parse_bye_rounds(r["bye_rounds"]) else 1,
                -r["projected"],
                r["price"],
            )
        )

    # Greedy fill starting with top projected per slot, then downgrade if over cap
    chosen: Dict[str, List[Dict[str, Any]]] = {}
    for pos, limit in SC_SLOT_LIMITS.items():
        chosen[pos] = list(by_pos[pos][:limit])

    def _total_cost() -> int:
        return sum(p["price"] for plist in chosen.values() for p in plist)

    # If over cap, swap the most expensive player for a cheaper unused player at the same position
    while _total_cost() > cap:
        best_swap: Optional[Tuple[float, str, int, Dict[str, Any]]] = None
        for pos in SC_POSITIONS:
            picked_names = {p["player"] for p in chosen[pos]}
            backups = [p for p in by_pos[pos] if p["player"] not in picked_names]
            for idx, cur in enumerate(chosen[pos]):
                for cand in backups:
                    if cand["price"] < cur["price"]:
                        pts_loss = max(0.0, cur["projected"] - cand["projected"])
                        savings = cur["price"] - cand["price"]
                        ratio = pts_loss / max(1, savings)
                        if best_swap is None or ratio < best_swap[0]:
                            best_swap = (ratio, pos, idx, cand)
        if best_swap is None:
            break
        _, pos_s, idx_s, cand_s = best_swap
        chosen[pos_s][idx_s] = cand_s

    squad = [dict(p) for pos in SC_POSITIONS for p in chosen[pos]]

    # Assign C and VC to the top 2 active (non-bye) projected scorers
    active = [p for p in squad if cur_rnd not in parse_bye_rounds(p["bye_rounds"])]
    active.sort(key=lambda r: r["projected"], reverse=True)
    if len(active) >= 1:
        active[0]["role"] = "C"
    if len(active) >= 2:
        active[1]["role"] = "VC"
    return squad


def summarize_squad(
    squad: Sequence[Dict[str, Any]],
    *,
    current_round: int = 1,
    salary_cap: int = DEFAULT_SALARY_CAP,
) -> Dict[str, Any]:
    """Compute squad salary cap, projected round points (with C/VC doubling), and bye coverage."""
    cur_rnd = max(1, _safe_int(current_round, 1))
    cap = max(0, _safe_int(salary_cap, DEFAULT_SALARY_CAP))

    total_value = 0
    playing_count = 0
    bye_count = 0
    base_points = 0.0
    pos_counts: Dict[str, int] = {pos: 0 for pos in SC_POSITIONS}

    captain: Optional[Dict[str, Any]] = None
    vice_captain: Optional[Dict[str, Any]] = None
    price_risers: List[str] = []

    for row in squad:
        name = str(row.get("player") or "").strip()
        if not name:
            continue
        pos = str(row.get("position") or "").strip().upper()
        if pos in pos_counts:
            pos_counts[pos] += 1
        price = max(0, _safe_int(row.get("price"), 0))
        be = _safe_float(row.get("breakeven"), 0.0)
        proj = max(0.0, _safe_float(row.get("projected"), 0.0))
        byes = parse_bye_rounds(row.get("bye_rounds"))
        role = str(row.get("role") or "").strip().upper()

        total_value += price
        on_bye = cur_rnd in byes
        if on_bye:
            bye_count += 1
        else:
            playing_count += 1
            base_points += proj
            if proj > be:
                price_risers.append(name)

        entry = {"player": name, "projected": proj, "on_bye": on_bye}
        if role == "C" and captain is None:
            captain = entry
        elif role == "VC" and vice_captain is None:
            vice_captain = entry

    captain_bonus = 0.0
    captain_note = "No Captain selected"
    if captain is not None:
        if not captain["on_bye"]:
            captain_bonus = captain["projected"]
            captain_note = f"C: {captain['player']} (+{captain['projected']:.0f} bonus)"
        elif vice_captain is not None and not vice_captain["on_bye"]:
            captain_bonus = vice_captain["projected"]
            captain_note = f"C ({captain['player']}) ON BYE -> VC {vice_captain['player']} (+{vice_captain['projected']:.0f} bonus)"
        else:
            captain_note = f"⚠️ C ({captain['player']}) ON BYE and no active VC!"
    elif vice_captain is not None and not vice_captain["on_bye"]:
        captain_note = f"VC set ({vice_captain['player']}) — assign a Captain (C) for 2x points"

    return {
        "player_count": playing_count + bye_count,
        "total_value": total_value,
        "cap_remaining": cap - total_value,
        "playing_count": playing_count,
        "bye_count": bye_count,
        "projected_points": round(base_points + captain_bonus, 1),
        "captain_bonus": round(captain_bonus, 1),
        "captain_note": captain_note,
        "position_counts": pos_counts,
        "price_risers_count": len(price_risers),
    }


def evaluate_trade(
    out_player: Dict[str, Any],
    in_price: Any,
    in_projected: Any,
    in_breakeven: Any,
    cap_remaining: int,
) -> Dict[str, Any]:
    """Evaluate a 1-for-1 SuperCoach trade for salary-cap legality and weekly points impact."""
    out_price = max(0, _safe_int(out_player.get("price"), 0))
    out_proj = _safe_float(out_player.get("projected"), 0.0)
    out_be = _safe_float(out_player.get("breakeven"), 0.0)

    new_price = max(0, _safe_int(in_price, 0))
    new_proj = max(0.0, _safe_float(in_projected, 0.0))
    new_be = _safe_float(in_breakeven, 0.0)

    net_cost = new_price - out_price
    new_cap = int(cap_remaining) - net_cost
    return {
        "net_cost": net_cost,
        "new_cap_remaining": new_cap,
        "cap_legal": new_cap >= 0,
        "points_delta": round(new_proj - out_proj, 1),
        "breakeven_delta": round(new_be - out_be, 1),
    }


# ---------------------------------------------------------------------------
# 4. Safe & Clamped Workspace State Persistence
# ---------------------------------------------------------------------------

def sanitize_settings(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Coerce and clamp settings so corrupt/hand-edited JSON never crashes UI widgets."""
    def _clamp(v: float, lo: float, hi: float) -> float:
        return max(lo, min(hi, v))

    return {
        "bankroll": _clamp(_safe_float(raw.get("bankroll"), 1000.0), 1.0, 1_000_000.0),
        "kelly_fraction": round(_clamp(_safe_float(raw.get("kelly_fraction"), 0.10), 0.05, 0.50) * 20) / 20,
        "max_bet_pct": round(_clamp(_safe_float(raw.get("max_bet_pct"), 2.0), 0.5, 25.0) * 2) / 2,
        "max_bet_dollar": _clamp(_safe_float(raw.get("max_bet_dollar"), 0.0), 0.0, 100_000.0),
        "min_edge_pct": round(_clamp(_safe_float(raw.get("min_edge_pct"), 2.0), 0.0, 15.0) * 2) / 2,
        "current_round": max(1, min(27, _safe_int(raw.get("current_round"), 1))),
        "salary_cap": max(1_000_000, min(20_000_000, _safe_int(raw.get("salary_cap"), DEFAULT_SALARY_CAP))),
    }


def default_workspace_state(*, include_sample_squad: bool = True) -> Dict[str, Any]:
    parsed = parse_weekly_csv(SAMPLE_WEEKLY_CSV)
    return {
        "settings": sanitize_settings({}),
        "weekly_csv": SAMPLE_WEEKLY_CSV,
        "matches": parsed["matches"],
        "player_pool": parsed["players"],
        "bets": [],
        "squad": [dict(p) for p in SAMPLE_SC_SQUAD] if include_sample_squad else [],
    }


def load_workspace_state(path: Path = DEFAULT_STATE_FILE) -> Dict[str, Any]:
    """Load persisted state safely, clamping corrupt settings and falling back cleanly."""
    p = Path(path)
    base = default_workspace_state(include_sample_squad=True)
    if not p.exists():
        return base
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return base
        merged = dict(base)
        if isinstance(raw.get("settings"), dict):
            merged["settings"] = sanitize_settings({**base["settings"], **raw["settings"]})
        if isinstance(raw.get("weekly_csv"), str):
            merged["weekly_csv"] = raw["weekly_csv"]
        if isinstance(raw.get("matches"), list):
            merged["matches"] = raw["matches"]
        if isinstance(raw.get("player_pool"), list):
            merged["player_pool"] = raw["player_pool"]
        if isinstance(raw.get("bets"), list):
            merged["bets"] = raw["bets"]
        if isinstance(raw.get("squad"), list):
            merged["squad"] = raw["squad"]
        return merged
    except Exception:
        return base


def save_workspace_state(state: Dict[str, Any], path: Path = DEFAULT_STATE_FILE) -> None:
    """Atomically write workspace state using a unique temp file + fsync + os.replace."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(state, indent=2)
    fd, tmp_name = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, p)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


if __name__ == "__main__":
    try:
        from nrl_app import main as _run_streamlit_app
    except ImportError:
        from apex_file_utility import main as _run_streamlit_app
    _run_streamlit_app()
