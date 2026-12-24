"""Unit and Streamlit AppTest suite for NRL Weekly Command Centre."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import nrl_supercoach_engine as eng  # noqa: E402


class TestNRLBettingEngine(unittest.TestCase):
    def test_tenth_kelly_caps_and_zero_on_no_edge(self):
        res = eng.calculate_bet_metrics(2.20, 50.0, bankroll=1000.0, kelly_fraction=0.10, max_bet_pct=2.0)
        self.assertTrue(res["valid"])
        self.assertTrue(res["is_plus_ev"])
        self.assertAlmostEqual(res["ev_pct"], 10.0, places=1)
        self.assertAlmostEqual(res["rec_stake"], 8.33, places=2)
        self.assertFalse(res["capped"])

        big = eng.calculate_bet_metrics(4.0, 75.0, bankroll=1000.0, kelly_fraction=0.10, max_bet_pct=2.0, max_bet_dollar=15.0)
        self.assertTrue(big["capped"])
        self.assertAlmostEqual(big["rec_stake"], 15.0, places=2)

        neg = eng.calculate_bet_metrics(1.80, 45.0, bankroll=1000.0)
        self.assertFalse(neg["is_plus_ev"])
        self.assertEqual(neg["rec_stake"], 0.0)

    def test_invalid_inputs_zero_even_with_override(self):
        for bad_odds, bad_prob in ((1.0, 50.0), (0.0, 50.0), (-2.0, 50.0), (2.0, 0.0), (2.0, 100.0), (float("nan"), 50.0)):
            res = eng.calculate_bet_metrics(bad_odds, bad_prob, bankroll=1000.0, stake_override=50.0)
            self.assertFalse(res["valid"])
            self.assertEqual(res["rec_stake"], 0.0)
            self.assertEqual(res["final_stake"], 0.0)

    def test_weekly_csv_drives_predictions_and_supercoach_optimizer(self):
        parsed = eng.parse_weekly_csv(eng.SAMPLE_WEEKLY_CSV)
        self.assertGreaterEqual(len(parsed["matches"]), 4)
        self.assertGreaterEqual(len(parsed["players"]), 14)

        preds = eng.build_weekly_predictions(parsed["matches"], bankroll=1000.0, min_edge_pct=2.0)
        self.assertEqual(preds[0]["call"], "+EV BET")
        self.assertGreater(preds[0]["rec_stake"], 0.0)

        squad = eng.optimize_supercoach_team(parsed["players"], current_round=1, salary_cap=eng.DEFAULT_SALARY_CAP)
        self.assertEqual(len(squad), 14)
        summary = eng.summarize_squad(squad, current_round=1, salary_cap=eng.DEFAULT_SALARY_CAP)
        self.assertGreaterEqual(summary["cap_remaining"], 0)
        self.assertGreater(summary["captain_bonus"], 0)

    def test_settlement_and_slate_summary(self):
        bets = [
            {"stake": 20.0, "odds": 2.50, "status": "Won", "ev_pct": 8.0},
            {"stake": 10.0, "odds": 2.00, "status": "Lost", "ev_pct": 4.0},
            {"stake": 15.0, "odds": 1.90, "status": "Void", "ev_pct": 2.0},
            {"stake": 12.0, "odds": 3.00, "status": "Pending", "ev_pct": 6.0},
        ]
        s = eng.summarize_bets(bets)
        self.assertAlmostEqual(s["realized_pnl"], 20.0, places=2)
        self.assertAlmostEqual(s["pending_exposure"], 12.0, places=2)
        self.assertAlmostEqual(s["hit_rate_pct"], 50.0, places=1)


class TestSuperCoachAndPersistence(unittest.TestCase):
    def test_squad_summary_captain_and_vc_bye_fallback(self):
        r1 = eng.summarize_squad(eng.SAMPLE_SC_SQUAD, current_round=1)
        self.assertEqual(r1["bye_count"], 0)
        self.assertAlmostEqual(r1["captain_bonus"], 88.0, places=1)

        r15 = eng.summarize_squad(eng.SAMPLE_SC_SQUAD, current_round=15)
        self.assertGreater(r15["bye_count"], 0)
        self.assertAlmostEqual(r15["captain_bonus"], 78.0, places=1)
        self.assertIn("VC", r15["captain_note"])

    def test_corrupt_settings_clamped_and_json_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "state.json"
            p.write_text(json.dumps({"settings": {"bankroll": "bad", "current_round": 999}}), encoding="utf-8")
            loaded = eng.load_workspace_state(path=p)
            self.assertEqual(loaded["settings"]["bankroll"], 1000.0)
            self.assertEqual(loaded["settings"]["current_round"], 27)

            loaded["settings"]["bankroll"] = 2500.0
            eng.save_workspace_state(loaded, path=p)
            loaded2 = eng.load_workspace_state(path=p)
            self.assertEqual(loaded2["settings"]["bankroll"], 2500.0)

    def test_small_bankroll_scaling_and_agent_json_roundtrip(self):
        small_cfg = eng.sanitize_settings({"bankroll": 1.0, "max_bet_pct": 20.0})
        self.assertEqual(small_cfg["bankroll"], 1.0)
        self.assertEqual(small_cfg["max_bet_pct"], 20.0)
        calc = eng.calculate_bet_metrics(2.50, 50.0, bankroll=5.0, kelly_fraction=0.20, max_bet_pct=20.0)
        self.assertTrue(calc["is_plus_ev"])
        self.assertGreater(calc["rec_stake"], 0.0)
        self.assertLessEqual(calc["rec_stake"], 1.0)

        sample = eng.parse_weekly_csv(eng.SAMPLE_WEEKLY_CSV)
        agent_parsed = eng.parse_weekly_json(json.dumps(sample))
        self.assertEqual(len(agent_parsed["matches"]), len(sample["matches"]))
        self.assertEqual(len(agent_parsed["players"]), len(sample["players"]))

        csv_back = eng.export_weekly_csv(agent_parsed["matches"], agent_parsed["players"])
        reparsed = eng.parse_weekly_csv(csv_back)
        self.assertEqual(len(reparsed["matches"]), len(sample["matches"]))
        self.assertEqual(len(reparsed["players"]), len(sample["players"]))

    def test_18_teams_perth_bears_aliases_and_2027_seed_feed(self):
        self.assertEqual(len(eng.NRL_TEAMS), 18)
        self.assertIn("Bears", eng.NRL_TEAMS)
        self.assertEqual(eng.normalize_team_name("Perth Bears"), "Bears")
        self.assertEqual(eng.normalize_team_name("Bears"), "Bears")
        self.assertEqual(eng.normalize_team_name("Wests Tigers"), "Tigers")

        feed_path = ROOT / "data" / "latest_round.json"
        self.assertTrue(feed_path.exists(), "data/latest_round.json must exist")
        parsed = eng.parse_weekly_json(feed_path.read_text(encoding="utf-8"))
        self.assertEqual(parsed["round"], 1)
        self.assertEqual(len(parsed["matches"]), 9)
        self.assertGreaterEqual(len(parsed["players"]), 20)
        bears_players = [p for p in parsed["players"] if p["team"] == "Bears"]
        self.assertGreaterEqual(len(bears_players), 2)
        self.assertTrue(parsed["updated_at"])
        self.assertTrue(parsed["source"])
        self.assertTrue(parsed["notes"])
        self.assertNotIn("supercoach", parsed["notes"].lower())

        # Backwards compatibility: plain JSON without metadata
        plain = eng.parse_weekly_json(json.dumps({"matches": parsed["matches"][:1], "players": []}))
        self.assertEqual(len(plain["matches"]), 1)
        self.assertIsNone(plain["round"])
        self.assertEqual(plain["notes"], "")

    def test_scout_agent_fence_stripping_and_validation(self):
        from scripts import weekly_scout_agent as agent

        feed_raw = (ROOT / "data" / "latest_round.json").read_text(encoding="utf-8")
        fenced = f"Here is the JSON:\n```json\n{feed_raw}\n```\n"
        ok, msg, parsed = agent.validate_feed_json(fenced)
        self.assertTrue(ok, msg)
        self.assertEqual(len(parsed["matches"]), 9)

        bad_ok, _, _ = agent.validate_feed_json("not json at all")
        self.assertFalse(bad_ok)


class TestStreamlitAppSmoke(unittest.TestCase):
    def test_apex_file_utility_renders_without_exception(self):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file(str(ROOT / "apex_file_utility.py"), default_timeout=20).run()
        self.assertFalse(at.exception, f"Streamlit AppTest raised: {at.exception}")
        self.assertEqual(len(at.tabs), 3)


if __name__ == "__main__":
    unittest.main()
