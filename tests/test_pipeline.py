#!/usr/bin/env python3
"""
Phase 1（MVP）パイプラインの自動検証テスト。
物理的オッズ遮断・確率正規化・市場ブレンド・合成オッズ・100円単位配分・見送り判定・
Log-loss計算・HTML生成までを一括検証する。
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

# scripts フォルダをインポートパスに追加
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "scripts"))

import calculate_ev_and_bets as calc
import evaluate_result as ev_res
import prepare_inputs as prep
import render_history_dashboard as dash
import render_report as render
import update_race_phase as phase_upd


class TestKeibaPipeline(unittest.TestCase):
    """競馬予想ツールの Phase 1 パイプライン全体テスト。"""

    def setUp(self) -> None:
        """テスト用の一時ディレクトリとサンプルレースデータを準備する。"""
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="keiba_test_"))
        self.race_dir = self.tmp_dir / "2026-12-27-sample"
        self.race_dir.mkdir(parents=True, exist_ok=True)

        self.full_input = {
            "race_meta": {
                "race_id": "2026-12-27-sample",
                "race_name": "テスト重賞",
                "grade": "G1",
                "date": "2026-12-27",
                "course": "中山",
                "surface": "芝",
                "distance_m": 2500,
                "track_condition": "良",
                "weather": "晴",
                "phase": "pre_day",
            },
            "runners": [
                {
                    "bracket": 1, "number": 1, "horse_name": "馬A", "sex_age": "牡4", "jockey": "騎手A",
                    "win_odds": 3.0, "popularity": 1, "sire": "父A", "dam_sire": "母父A",
                    "recent_races": [{"finish": "1着"}, {"finish": "2着"}, {"finish": "1着"}],
                },
                {
                    "bracket": 2, "number": 2, "horse_name": "馬B", "sex_age": "牡5", "jockey": "騎手B",
                    "win_odds": 5.0, "popularity": 2, "sire": "父B", "dam_sire": "母父B",
                    "recent_races": [{"finish": "3着"}, {"finish": "1着"}, {"finish": "4着"}],
                },
                {
                    "bracket": 3, "number": 3, "horse_name": "馬C", "sex_age": "牝4", "jockey": "騎手C",
                    "win_odds": 8.0, "popularity": 3, "sire": "父C", "dam_sire": "母父C",
                    "recent_races": [{"finish": "2着"}, {"finish": "5着"}, {"finish": "2着"}],
                },
                {
                    "bracket": 4, "number": 4, "horse_name": "馬D", "sex_age": "牡3", "jockey": "騎手D",
                    "win_odds": 15.0, "popularity": 4, "sire": "父D", "dam_sire": "母父D",
                    "recent_races": [{"finish": "1着"}, {"finish": "1着"}], "career_under_3": True,
                },
            ],
            "historical_trends": {
                "period": "過去10年",
                "popularity_rule": "上位人気中心",
                "bracket_rule": "内枠有利",
                "running_style_rule": "先行有利",
                "rotation_rule": "前走重賞組",
                "age_rule": "3〜5歳中心",
                "bloodline_rule": "SS系中心",
            },
            "public_sentiment": {"consensus_favorites": ["馬A"]},
        }
        prep.save_json(self.race_dir / "race_input_full.json", self.full_input)

        self.blind_eval = {
            "scenarios": [
                {
                    "id": "scenario_A",
                    "name": "本線：消耗戦",
                    "probability": 0.7,
                    "condition": "良馬場・ミドルペース",
                    "pace_summary": "前が流れて好位勢有利",
                    "horse_evaluations": [
                        {"number": 1, "scores": {"base_ability": 35, "pace_course_fit": 22, "risk_penalty": -2, "undervalued_bonus": 0}},
                        {"number": 2, "scores": {"base_ability": 32, "pace_course_fit": 26, "risk_penalty": 0, "undervalued_bonus": 8}},
                        {"number": 3, "scores": {"base_ability": 26, "pace_course_fit": 18, "risk_penalty": -4, "undervalued_bonus": 5}},
                        {"number": 4, "scores": {"base_ability": 20, "pace_course_fit": 15, "risk_penalty": -8, "undervalued_bonus": 3}},
                    ],
                },
                {
                    "id": "scenario_B",
                    "name": "対抗：スロー差し",
                    "probability": 0.3,
                    "condition": "スローペース",
                    "pace_summary": "上がり勝負",
                    "horse_evaluations": [
                        {"number": 1, "scores": {"base_ability": 35, "pace_course_fit": 18, "risk_penalty": -5, "undervalued_bonus": 0}},
                        {"number": 2, "scores": {"base_ability": 32, "pace_course_fit": 20, "risk_penalty": -2, "undervalued_bonus": 8}},
                        {"number": 3, "scores": {"base_ability": 26, "pace_course_fit": 26, "risk_penalty": 0, "undervalued_bonus": 5}},
                        {"number": 4, "scores": {"base_ability": 20, "pace_course_fit": 22, "risk_penalty": -4, "undervalued_bonus": 3}},
                    ],
                },
            ],
            "bet_candidates_by_scenario": {
                "scenario_A": [
                    {"ticket_type": "3連複", "selection": "1-2-3", "role": "main", "odds": 8.5, "estimated_ev": 1.25, "reason": "本線"},
                    {"ticket_type": "3連複", "selection": "1-2-4", "role": "value", "odds": 16.0, "estimated_ev": 1.35, "reason": "中穴"},
                    {"ticket_type": "3連複", "selection": "2-3-4", "role": "insurance", "odds": 28.0, "estimated_ev": 1.10, "reason": "裏目保険"},
                ]
            },
        }
        prep.save_json(self.race_dir / "blind_evaluation.json", self.blind_eval)

    def tearDown(self) -> None:
        """テスト用一時ディレクトリを削除する。"""
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_physical_odds_stripping(self) -> None:
        """Stage 0：オッズ・人気・市場支持情報が物理的に完全除去されることを確認する。"""
        blind_path, summary_path = prep.process_race_input(self.race_dir / "race_input_full.json", strict=True)
        blind_data = prep.load_json(blind_path)
        summary = prep.load_json(summary_path)
        self.assertEqual(summary["completeness_pct"], 100.0)
        self.assertNotIn("public_sentiment", blind_data)
        for runner in blind_data["runners"]:
            self.assertNotIn("win_odds", runner)
            self.assertNotIn("popularity", runner)

    def test_strict_gate_blocks_incomplete_research(self) -> None:
        """調査不足（前走1走のみ・血統欠損・過去傾向不足）がstrictモードで必ずエラー停止することを確認する。"""
        incomplete = {
            "race_meta": self.full_input["race_meta"],
            "runners": [
                {"bracket": 1, "number": 1, "horse_name": "馬A", "sex_age": "牡4", "jockey": "騎手A", "recent_races": [{"finish": "1着"}]},
                {"bracket": 2, "number": 2, "horse_name": "馬B", "sex_age": "牡5", "jockey": "騎手B", "recent_races": [{"finish": "2着"}]},
            ],
            "historical_trends": {"period": "過去10年"},
        }
        with self.assertRaises(ValueError) as ctx:
            prep.validate_race_input(incomplete, strict=True)
        self.assertIn("調査品質ゲートエラー", str(ctx.exception))

    def test_stage_b_probabilities_and_allocation(self) -> None:
        """Stage B：勝率合計が1.0になり、資金配分合計が3,000円と一致することを確認する。"""
        out_path = calc.run_stage_b(self.race_dir, budget_yen=3000)
        res = calc.load_json(out_path)
        checks = res["probability_sum_check"]
        self.assertAlmostEqual(checks["llm_sum"], 1.0, places=5)
        self.assertAlmostEqual(checks["market_sum"], 1.0, places=5)
        self.assertAlmostEqual(checks["final_sum"], 1.0, places=5)

        plan_bal = res["bet_plans"]["balanced"]
        self.assertIn("conservative", res["bet_plans"])
        self.assertIn("balanced", res["bet_plans"])
        self.assertIn("aggressive", res["bet_plans"])
        self.assertEqual(plan_bal["decision"], "BET")
        self.assertEqual(plan_bal["total_allocated_yen"], 3000)
        for item in plan_bal["allocations"]:
            self.assertEqual(item["stake_yen"] % 100, 0)

    def test_aggressive_keeps_strong_favorite_as_axis(self) -> None:
        """aggressive コースでも、ブレンド1位の強い1番人気が1着軸に残ることを確認する。"""
        metrics = [
            {"number": 5, "horse_name": "強い1人気", "win_odds": 2.2, "final_win_prob": 0.42, "market_win_prob": 0.36, "win_ev": 0.92},
            {"number": 1, "horse_name": "対抗馬", "win_odds": 4.7, "final_win_prob": 0.17, "market_win_prob": 0.17, "win_ev": 0.80},
            {"number": 14, "horse_name": "中穴A", "win_odds": 19.9, "final_win_prob": 0.08, "market_win_prob": 0.04, "win_ev": 1.59},
            {"number": 11, "horse_name": "大穴B", "win_odds": 62.3, "final_win_prob": 0.04, "market_win_prob": 0.013, "win_ev": 2.49},
        ]
        cands = calc.build_default_candidates_for_profile(metrics, "aggressive")
        self.assertTrue(len(cands) > 0)
        self.assertTrue(all(c["selection"].startswith("5→") for c in cands))

    def test_skip_when_low_ev(self) -> None:
        """期待値1.0未満しか存在しない場合に正しく見送り（0円）になることを確認する。"""
        low_ev_bets = [
            {"ticket_type": "単勝", "selection": "1 馬A", "role": "main", "odds": 2.0, "estimated_ev": 0.85}
        ]
        result = calc.allocate_bets(low_ev_bets, budget_yen=3000)
        self.assertEqual(result["decision"], "SKIP")
        self.assertEqual(result["total_allocated_yen"], 0)

    def test_render_and_evaluate(self) -> None:
        """Stage C（HTML生成）と Stage D（Log-loss比較検証）がエラーなく完走することを確認する。"""
        prep.process_race_input(self.race_dir / "race_input_full.json")
        calc.run_stage_b(self.race_dir, budget_yen=3000)
        html_file = render.render_html_report(self.race_dir, self.tmp_dir / "outputs")
        self.assertTrue(html_file.exists())
        self.assertIn("テスト重賞", html_file.read_text(encoding="utf-8"))

        eval_rec = ev_res.evaluate_race(
            self.race_dir,
            winner_num=2,
            win_payout_per_100=500,
            actual_stake_yen=3000,
            actual_payout_yen=8500,
            history_path=self.tmp_dir / "history" / "results.json",
        )
        self.assertTrue(eval_rec["log_loss"]["beat_market"])
        self.assertEqual(eval_rec["betting_summary"]["roi_pct"], 283.3)

    def test_detect_axis_strategy_modes(self) -> None:
        """1位勝率の70%ラインで1〜3頭軸および4頭以上（超混戦）が正しく判定されることを確認する。"""
        # 1頭軸（一強型）
        single = [
            {"bracket": 1, "number": 1, "horse_name": "A", "final_win_prob": 0.40},
            {"bracket": 2, "number": 2, "horse_name": "B", "final_win_prob": 0.18},
        ]
        self.assertEqual(calc.detect_axis_strategy(single)["mode"], "single_axis")

        # 3頭軸（3強混戦型：有馬記念相当）
        triple = [
            {"bracket": 1, "number": 1, "horse_name": "A", "final_win_prob": 0.21},
            {"bracket": 1, "number": 2, "horse_name": "B", "final_win_prob": 0.165},
            {"bracket": 6, "number": 11, "horse_name": "C", "final_win_prob": 0.156},
            {"bracket": 5, "number": 10, "horse_name": "D", "final_win_prob": 0.098},
        ]
        res3 = calc.detect_axis_strategy(triple)
        self.assertEqual(res3["mode"], "triple_axis")
        self.assertEqual(res3["axis_count"], 3)

        # 4頭以上（超・大混戦型）
        chaotic = [
            {"bracket": 1, "number": 1, "horse_name": "A", "final_win_prob": 0.15},
            {"bracket": 2, "number": 2, "horse_name": "B", "final_win_prob": 0.14},
            {"bracket": 3, "number": 3, "horse_name": "C", "final_win_prob": 0.13},
            {"bracket": 4, "number": 4, "horse_name": "D", "final_win_prob": 0.12},
        ]
        self.assertEqual(calc.detect_axis_strategy(chaotic)["mode"], "chaotic")

    def test_budget_recommendation_and_cap(self) -> None:
        """EV基準超の買い目が上限点数を超えたとき、おすすめ予算（100円単位）と3倍超警告が出ることを確認する。"""
        many_cands = [
            {
                "ticket_type": "3連複（参考オッズ）",
                "selection": f"1-2-{i}",
                "tier": "main" if i <= 5 else "sub",
                "estimated_prob": 0.05,
                "odds": 30.0,
                "estimated_ev": 1.50,
            }
            for i in range(3, 15)
        ]
        plan = calc.allocate_bets_for_profile(many_cands, budget_yen=3000, profile="balanced")
        rec = plan["budget_recommendation"]
        self.assertTrue(rec["needs_more_budget"])
        self.assertGreater(rec["recommended_budget_yen"], 3000)
        self.assertEqual(rec["recommended_budget_yen"] % 100, 0)
        self.assertGreater(rec["dropped_ev_count"], 0)

        # 低予算（400円）で多点数候補を渡すと3倍超の増額非推奨警告が出ることを確認
        plan_low = calc.allocate_bets_for_profile(many_cands, budget_yen=400, profile="balanced")
        self.assertTrue(plan_low["budget_recommendation"]["over_cap_warning"])

        # 6,000円（3,100〜10,000円帯・上限12点）で15点候補を渡しても6,100円ループにならず、
        # 次の予算帯（10,100円）が案内されることを確認
        many_cands_15 = [
            {
                "ticket_type": "3連複（参考オッズ）",
                "selection": f"1-2-{i}",
                "tier": "main" if i <= 5 else "sub",
                "estimated_prob": 0.05,
                "odds": 30.0,
                "estimated_ev": 1.50,
            }
            for i in range(3, 18)
        ]
        plan_mid = calc.allocate_bets_for_profile(many_cands_15, budget_yen=6000, profile="balanced")
        self.assertEqual(plan_mid["budget_recommendation"]["recommended_budget_yen"], 10100)

    def test_formation_guide_generation(self) -> None:
        """3連単買い目から 1着（軸）・2着候補・3着候補 のフォーメーション早見表が生成されることを確認する。"""
        metrics = [
            {"bracket": 1, "number": 1, "horse_name": "馬A", "final_win_prob": 0.30},
            {"bracket": 2, "number": 2, "horse_name": "馬B", "final_win_prob": 0.20},
            {"bracket": 3, "number": 3, "horse_name": "馬C", "final_win_prob": 0.10},
        ]
        allocs = [
            {"ticket_type": "3連単（参考オッズ）", "selection": "1→2→3"},
            {"ticket_type": "3連単（参考オッズ）", "selection": "1→3→2"},
        ]
        guide = calc.build_formation_guide(allocs, metrics, calc.detect_axis_strategy(metrics))
        self.assertEqual(len(guide), 1)
        self.assertEqual(guide[0]["columns"][0]["label"], "1着（軸）")
        self.assertEqual(guide[0]["columns"][0]["horses"][0]["number"], 1)

    def test_conservative_prob_filter_triggers_skip(self) -> None:
        """安全コースで的中率3%未満の大穴しかない場合、大穴へ逃げず素直に見送り（SKIP）になることを確認する。"""
        longshot_only = [
            {
                "ticket_type": "馬連（参考オッズ）",
                "selection": "1-12",
                "tier": "sub",
                "estimated_prob": 0.006,
                "odds": 220.0,
                "estimated_ev": 1.32,
            }
        ]
        plan = calc.allocate_bets_for_profile(longshot_only, budget_yen=3000, profile="conservative")
        self.assertEqual(plan["decision"], "SKIP")
        self.assertEqual(plan["total_allocated_yen"], 0)

    def test_scenario_plans_and_story_rendering(self) -> None:
        """シナリオ別決め打ちプラン・削ぎ落とし戦略が生成され、HTMLに思考プロセスが描画されることを確認する。"""
        prep.process_race_input(self.race_dir / "race_input_full.json")
        out_json = calc.run_stage_b(self.race_dir, budget_yen=3000)
        ev_data = calc.load_json(out_json)
        self.assertIn("scenario_plans", ev_data)
        self.assertIn("scenario_A", ev_data["scenario_plans"])
        self.assertIn("scenario_B", ev_data["scenario_plans"])
        self.assertIn("compact_strategy", ev_data)

        html_file = render.render_html_report(self.race_dir, self.tmp_dir / "outputs")
        html_text = html_file.read_text(encoding="utf-8")
        self.assertIn("予想の思考プロセス（なぜこの予想になったのか）", html_text)
        self.assertIn("混戦レースでの現実的な 3 つの戦略", html_text)

    def test_phase2_update_and_diff_panel(self) -> None:
        """Phase 2：3段階更新でスナップショット保存・馬体重±10kg警告・差分パネル描画が動くことを確認する。"""
        prep.process_race_input(self.race_dir / "race_input_full.json")
        calc.run_stage_b(self.race_dir, budget_yen=3000)

        patch_path = self.tmp_dir / "patch.json"
        prep.save_json(
            patch_path,
            {
                "race_meta": {"track_condition": "稍重", "weather": "曇"},
                "runners": [
                    {"number": 1, "win_odds": 2.4, "place_odds_min": 1.2, "place_odds_max": 1.5, "body_weight": 502, "body_weight_diff": 12},
                    {"number": 2, "win_odds": 6.2, "place_odds_min": 1.8, "place_odds_max": 2.4, "body_weight": 480, "body_weight_diff": -2},
                    {"number": 3, "win_odds": 7.5, "place_odds_min": 2.0, "place_odds_max": 2.8},
                ],
            },
        )
        diff_path = phase_upd.run_phase_update(self.race_dir, new_phase="pre_race", patch_path=patch_path)
        diff_data = prep.load_json(diff_path)
        self.assertEqual(diff_data["new_phase"], "pre_race")
        self.assertEqual(len(diff_data["weight_alerts"]), 1)
        self.assertTrue((self.race_dir / "snapshots").exists())

        html_file = render.render_html_report(self.race_dir, self.tmp_dir / "outputs")
        self.assertIn("フェーズ差分アップデート", html_file.read_text(encoding="utf-8"))

    def test_phase2_history_dashboard(self) -> None:
        """Phase 2：結果履歴から成績ダッシュボード HTML が正常生成されることを確認する。"""
        prep.process_race_input(self.race_dir / "race_input_full.json")
        calc.run_stage_b(self.race_dir, budget_yen=3000)
        hist_path = self.tmp_dir / "history" / "results.json"
        ev_res.evaluate_race(self.race_dir, winner_num=2, win_payout_per_100=500, actual_stake_yen=3000, actual_payout_yen=8500, history_path=hist_path)

        dash_file = dash.render_dashboard(history_path=hist_path, output_dir=self.tmp_dir / "outputs")
        self.assertTrue(dash_file.exists())
        text = dash_file.read_text(encoding="utf-8")
        self.assertIn("競馬予想・成績＆検証ダッシュボード", text)
        self.assertIn("テスト重賞", text)

    def test_v3_all_ticket_simulation_and_exact_union(self) -> None:
        """v3.0：全券種シミュレーション・和集合的中率(<=1.0)・2モード自動選出・HTML描画を確認する。"""
        prep.process_race_input(self.race_dir / "race_input_full.json")
        out_json = calc.run_stage_b(self.race_dir, budget_yen=6000)
        ev_data = calc.load_json(out_json)

        self.assertIn("v3_strategy", ev_data)
        v3 = ev_data["v3_strategy"]
        self.assertGreaterEqual(len(v3["all_strategies"]), 7)
        self.assertIn("hit_rate_max", v3["recommendations"])
        self.assertIn("hit_x_double", v3["recommendations"])

        for st in v3["all_strategies"]:
            self.assertEqual(st["total_allocated_yen"], 6000)
            self.assertLessEqual(st["hit_prob"], 1.0)
            self.assertLessEqual(st["profit_prob"], st["hit_prob"] + 1e-6)

        html_file = render.render_html_report(self.race_dir, self.tmp_dir / "outputs")
        html_text = html_file.read_text(encoding="utf-8")
        self.assertIn("今回のおすすめ買い方（全券種比較・的中重視）", html_text)
        self.assertIn("全 8 パターンの比較表（どの買い方が一番当たりやすいか）", html_text)


if __name__ == "__main__":
    unittest.main()
