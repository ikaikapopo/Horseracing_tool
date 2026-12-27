#!/usr/bin/env python3
"""
Stage B（オッズ開示・確率正規化・市場ブレンド・EV判定・3コース自動資金配分）を行うスクリプト。

予算帯 × リスク許容度（conservative / balanced / aggressive）の 3 コース分を
1 回の実行ですべて算出し、比較しやすい形で ev_and_allocation.json へ出力します。

数理検証レポートに基づく 4 つの安全設計を組み込んでいます：
1. 合成オッズ下限をリスク別に分離（conservative: 1.5倍 / balanced: 2.5倍 / aggressive: 4.0倍）
2. トリガミ回避（配分×オッズ >= 予算）は本線のみ必須とし、押さえはティア比率上限を優先
3. ティアごとに点数枠を先に割り当て、本線は「的中率×EV」順で採用（Optimizer's Curse防止）
4. 1番人気であっても能力評価・ブレンド勝率が最上位なら aggressive でも軸から外さない

使い方:
    python scripts/calculate_ev_and_bets.py data/races/YYYY-MM-DD-sample-race --budget 3000
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

# 基本モデルパラメータ
DEFAULT_TEMPERATURE = 10.0
DEFAULT_LLM_WEIGHT = 0.35
DEFAULT_BUDGET_YEN = 3000
DEFAULT_RISK_PROFILE = "balanced"
# Benter ランキングモデルの着順段階別減衰パラメータ（Pearce 2026 に基づく初期目安）
DEFAULT_DAMPENING_2ND = 0.85
DEFAULT_DAMPENING_3RD = 0.75
# 適応的軸頭数判定の相対閾値（1位勝率の 70% 以上を軸候補とする：Min-p 理論準拠）
DEFAULT_AXIS_RELATIVE_THRESHOLD = 0.70
# おすすめ予算の安全上限倍率（指定予算の 3 倍を超える場合は増額非推奨と警告する）
MAX_RECOMMENDED_BUDGET_MULTIPLIER = 3.0
# 安全コース（conservative）で許容する最低推定的中率（3%未満の大穴すり抜けを防止し見送りへ導く）
MIN_CONSERVATIVE_PROB = 0.03

# リスク許容度ごとの基本設定（合成オッズ下限・ティア比率目安・ラベル）
RISK_PROFILES: dict[str, dict[str, Any]] = {
    "conservative": {
        "label": "安全コース（堅実回収重視）",
        "min_synthetic_odds": 1.5,
        "tier_ratios": {"main": 0.75, "sub": 0.25, "longshot": 0.00},
        "sub_max_ratio": 0.30,
        "longshot_max_ratio": 0.00,
    },
    "balanced": {
        "label": "標準コース（バランス重視）",
        "min_synthetic_odds": 2.5,
        "tier_ratios": {"main": 0.60, "sub": 0.23, "longshot": 0.17},
        "sub_max_ratio": 0.25,
        "longshot_max_ratio": 0.20,
    },
    "aggressive": {
        "label": "高配当コース（EV上振れ重視）",
        "min_synthetic_odds": 4.0,
        "tier_ratios": {"main": 0.40, "sub": 0.18, "longshot": 0.42},
        "sub_max_ratio": 0.20,
        "longshot_max_ratio": 0.50,
    },
}

TIER_LABELS = {
    "main": "本線",
    "sub": "押さえ・裏目",
    "longshot": "大穴・上振れ",
}


def get_budget_tier_rules(budget_yen: int, profile: str) -> dict[str, Any]:
    """
    予算帯 × リスク許容度に応じた「推奨券種・上限点数・EV閾値」のルールを返す。
    """
    if budget_yen <= 3000:
        table = {
            "conservative": {"tickets": "単勝1〜2点 / 馬連3〜5点", "max_points": 5, "ev_threshold": 1.05},
            "balanced": {"tickets": "3連複フォーメーション", "max_points": 7, "ev_threshold": 1.15},
            "aggressive": {"tickets": "馬単・3連単少数点（軸1頭）", "max_points": 8, "ev_threshold": 1.25},
        }
    elif budget_yen <= 10000:
        table = {
            "conservative": {"tickets": "馬連・ワイド中心", "max_points": 8, "ev_threshold": 1.05},
            "balanced": {"tickets": "3連複・馬連併用", "max_points": 12, "ev_threshold": 1.15},
            "aggressive": {"tickets": "3連単フォーメーション", "max_points": 18, "ev_threshold": 1.25},
        }
    else:
        table = {
            "conservative": {"tickets": "単勝・複勝＋馬連", "max_points": 10, "ev_threshold": 1.05},
            "balanced": {"tickets": "3連複＋3連単本線", "max_points": 16, "ev_threshold": 1.15},
            "aggressive": {"tickets": "3連単多点（期待値特化）", "max_points": 30, "ev_threshold": 1.30},
        }
    rule = dict(table[profile])
    rule.update(RISK_PROFILES[profile])
    return rule


def load_json(file_path: Path) -> dict[str, Any]:
    """UTF-8 の JSON ファイルを読み込んで辞書として返す。"""
    with file_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(file_path: Path, payload: dict[str, Any]) -> None:
    """辞書データを読みやすい整形済み UTF-8 JSON として保存する。"""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def compute_total_score(axis_scores: dict[str, float]) -> float:
    """4つの評価基準（基礎能力・展開適性・リスク減点・過小評価要因）を合計する。"""
    base_ability = float(axis_scores.get("base_ability", 0.0))
    pace_course_fit = float(axis_scores.get("pace_course_fit", 0.0))
    risk_penalty = float(axis_scores.get("risk_penalty", 0.0))
    undervalued_bonus = float(axis_scores.get("undervalued_bonus", 0.0))
    return round(base_ability + pace_course_fit + risk_penalty + undervalued_bonus, 3)


def softmax_probabilities(scores_by_num: dict[int, float], temperature: float = DEFAULT_TEMPERATURE) -> dict[int, float]:
    """合計スコアをソフトマックス関数で「全頭合計 1.0（100%）」の独自勝率に変換する。"""
    if temperature <= 0:
        raise ValueError("temperature は正の数である必要があります。")
    if not scores_by_num:
        raise ValueError("スコアが空です。")

    max_score = max(scores_by_num.values())
    exp_map = {num: math.exp((score - max_score) / temperature) for num, score in scores_by_num.items()}
    total_exp = sum(exp_map.values())
    return {num: val / total_exp for num, val in exp_map.items()}


def combine_scenario_probabilities(
    scenario_probs: dict[str, dict[int, float]],
    scenario_weights: dict[str, float],
) -> dict[int, float]:
    """シナリオ A / B それぞれの独自勝率を生起確率で加重平均して統合する。"""
    weight_sum = sum(scenario_weights.values())
    if weight_sum <= 0:
        raise ValueError("シナリオ生起確率の合計は正である必要があります。")

    normalized_weights = {k: v / weight_sum for k, v in scenario_weights.items()}
    all_nums: set[int] = set()
    for probs in scenario_probs.values():
        all_nums.update(probs.keys())

    combined = {
        num: sum(normalized_weights[s_key] * scenario_probs[s_key].get(num, 0.0) for s_key in normalized_weights)
        for num in sorted(all_nums)
    }
    total = sum(combined.values())
    return {num: val / total for num, val in combined.items()}


def compute_place_market_probabilities(runners: list[dict[str, Any]]) -> dict[int, float]:
    """
    複勝オッズ（place_odds または place_odds_min / place_odds_max の中央値）が入力されている場合、
    控除率（20%）を除いた「市場の3着内率（合計 3.0 目安）」を逆算して返す。未入力時は空辞書を返す。
    """
    raw_inv: dict[int, float] = {}
    for runner in runners:
        num = int(runner["number"])
        p_odds = runner.get("place_odds")
        if p_odds is None:
            p_min = runner.get("place_odds_min")
            p_max = runner.get("place_odds_max")
            if isinstance(p_min, (int, float)) and isinstance(p_max, (int, float)) and p_min > 0:
                p_odds = (float(p_min) + float(p_max)) / 2.0
            elif isinstance(p_min, (int, float)) and p_min > 0:
                p_odds = float(p_min)
        if isinstance(p_odds, (int, float)) and float(p_odds) > 0:
            raw_inv[num] = 1.0 / float(p_odds)

    if len(raw_inv) < 3:
        return {}

    total_inv = sum(raw_inv.values())
    if total_inv <= 0:
        return {}
    # 3着内枠（3頭分）へ正規化し、各馬の上限を 0.95 でクリップ
    return {num: min(0.95, (val / total_inv) * 3.0) for num, val in raw_inv.items()}


def compute_market_probabilities(runners: list[dict[str, Any]]) -> dict[int, float]:
    """単勝オッズから控除率を取り除いた「市場想定勝率（全頭合計 1.0）」を逆算する。"""
    inv_odds: dict[int, float] = {}
    for runner in runners:
        num = int(runner["number"])
        odds = runner.get("win_odds")
        if odds is not None and float(odds) > 0:
            inv_odds[num] = 1.0 / float(odds)

    if not inv_odds:
        n = len(runners)
        return {int(r["number"]): 1.0 / n for r in runners}

    fallback_inv = min(inv_odds.values()) * 0.5
    for runner in runners:
        num = int(runner["number"])
        if num not in inv_odds:
            inv_odds[num] = fallback_inv

    total_inv = sum(inv_odds.values())
    return {num: val / total_inv for num, val in inv_odds.items()}


def blend_probabilities_benter(
    llm_probs: dict[int, float],
    market_probs: dict[int, float],
    alpha: float = DEFAULT_LLM_WEIGHT,
) -> dict[int, float]:
    """独自勝率と市場勝率を対数線形結合（Bill Benter 型）で統合する。"""
    if not (0.0 <= alpha <= 1.0):
        raise ValueError("alpha は 0.0〜1.0 の範囲で指定してください。")

    eps = 1e-9
    raw_blended = {
        num: (max(llm_probs[num], eps) ** alpha) * (max(market_probs.get(num, eps), eps) ** (1.0 - alpha))
        for num in llm_probs
    }
    total = sum(raw_blended.values())
    return {num: val / total for num, val in raw_blended.items()}


def calculate_synthetic_odds(odds_list: list[float]) -> float:
    """相互排他な買い目群の合成オッズ（1 / sum(1 / odds_k)）を計算する。"""
    valid_odds = [o for o in odds_list if o > 0]
    if not valid_odds:
        return 0.0
    inv_sum = sum(1.0 / o for o in valid_odds)
    return 1.0 / inv_sum if inv_sum > 0 else 0.0


def _normalize_tier(raw_role: str) -> str:
    """買い目の役割表記を main / sub / longshot の 3 ティアへ正規化する。"""
    r = raw_role.lower().strip()
    if r in ("main", "本線"):
        return "main"
    if r in ("sub", "insurance", "押さえ", "裏目", "保険"):
        return "sub"
    return "longshot"


def estimate_pair_prob_benter(
    prob_map: dict[int, float],
    h1: int,
    h2: int,
    delta2: float = DEFAULT_DAMPENING_2ND,
) -> float:
    """
    Benter ランキングモデル（2着減衰パラメータ delta2）を用いて、
    馬番 h1 と h2 が 1-2 着（順不同・馬連）に入る確率を算出する。
    """
    eps = 1e-9
    def cond_2nd(first: int, second: int) -> float:
        denom = sum(max(p, eps) ** delta2 for num, p in prob_map.items() if num != first)
        return (max(prob_map.get(second, eps), eps) ** delta2) / max(denom, eps)

    p_12 = prob_map.get(h1, 0.0) * cond_2nd(h1, h2)
    p_21 = prob_map.get(h2, 0.0) * cond_2nd(h2, h1)
    return min(0.95, p_12 + p_21)


def estimate_trifecta_prob_benter(
    prob_map: dict[int, float],
    h1: int,
    h2: int,
    h3: int,
    delta2: float = DEFAULT_DAMPENING_2ND,
    delta3: float = DEFAULT_DAMPENING_3RD,
) -> float:
    """
    Benter ランキングモデル（2着 delta2, 3着 delta3）を用いて、
    指定着順（1着 h1 → 2着 h2 → 3着 h3）の 3 連単確率を算出する。
    """
    eps = 1e-9
    p1 = prob_map.get(h1, 0.0)
    denom2 = sum(max(p, eps) ** delta2 for num, p in prob_map.items() if num != h1)
    p2_cond = (max(prob_map.get(h2, eps), eps) ** delta2) / max(denom2, eps)
    denom3 = sum(max(p, eps) ** delta3 for num, p in prob_map.items() if num not in (h1, h2))
    p3_cond = (max(prob_map.get(h3, eps), eps) ** delta3) / max(denom3, eps)
    return min(0.80, p1 * p2_cond * p3_cond)


def estimate_trio_prob_benter(
    prob_map: dict[int, float],
    h1: int,
    h2: int,
    h3: int,
    delta2: float = DEFAULT_DAMPENING_2ND,
    delta3: float = DEFAULT_DAMPENING_3RD,
) -> float:
    """
    Benter ランキングモデルを用いて、馬番 h1, h2, h3 が 1-2-3 着（順不同・3連複）に入る確率を算出する。
    """
    perms = [(h1, h2, h3), (h1, h3, h2), (h2, h1, h3), (h2, h3, h1), (h3, h1, h2), (h3, h2, h1)]
    total = sum(estimate_trifecta_prob_benter(prob_map, a, b, c, delta2=delta2, delta3=delta3) for a, b, c in perms)
    return min(0.90, total)


def detect_axis_strategy(
    horse_metrics: list[dict[str, Any]],
    relative_threshold: float = DEFAULT_AXIS_RELATIVE_THRESHOLD,
) -> dict[str, Any]:
    """
    ブレンド勝率 1 位に対する相対比率（p_k >= 0.70 * p_1）を用いて、
    レースの混戦度と最適な軸頭数（1〜3頭／4頭以上は超混戦）を自動判定する。
    """
    if not horse_metrics:
        return {
            "mode": "chaotic",
            "label": "判定不能",
            "sub_strategy": "見送り",
            "description": "出走馬データが不足しています。",
            "relative_threshold": relative_threshold,
            "axis_count": 0,
            "axis_horses": [],
            "top_ratios": [],
        }

    top_prob = max(float(horse_metrics[0].get("final_win_prob", 0.0)), 1e-9)
    top_ratios: list[dict[str, Any]] = []
    axis_horses: list[dict[str, Any]] = []

    for idx, h in enumerate(horse_metrics):
        prob = float(h.get("final_win_prob", 0.0))
        ratio = prob / top_prob
        entry = {
            "rank": idx + 1,
            "bracket": h.get("bracket"),
            "number": int(h["number"]),
            "horse_name": str(h["horse_name"]),
            "final_win_prob": round(prob, 5),
            "ratio_to_top": round(ratio, 3),
        }
        if idx < 6:
            top_ratios.append(entry)
        if ratio >= relative_threshold:
            axis_horses.append(entry)

    axis_count = len(axis_horses)
    if axis_count <= 1:
        mode = "single_axis"
        label = "一強型（1頭軸）"
        sub_strategy = "1頭軸流し"
        description = "1位が抜けた評価のため、1頭軸から相手・妙味ヒモへ流す構成が最適です。"
    elif axis_count == 2:
        mode = "dual_axis"
        label = "2強型（W軸）"
        p2 = float(horse_metrics[1].get("final_win_prob", 0.0))
        p3 = float(horse_metrics[2].get("final_win_prob", 0.0)) if len(horse_metrics) >= 3 else 0.0
        if p3 > 0 and (p2 / p3) >= 1.3:
            sub_strategy = "AND型（2頭軸流し）"
            description = "上位2頭が3位以下を離しているため、2頭軸で相手へ流す構成が有効です。"
        else:
            sub_strategy = "OR型（1列目2頭フォーメーション）"
            description = "上位2頭が拮抗し3位も僅差のため、1列目2頭のフォーメーションで片軸抜けに備えます。"
    elif axis_count == 3:
        mode = "triple_axis"
        label = "3強混戦型（3頭軸）"
        sub_strategy = "3頭軸（ボックス＋高EV少数厳選）"
        description = "上位3頭が1位勝率の70%以上で拮抗しています。3頭ボックスを軸に高EV買い目を厳選します。"
    else:
        mode = "chaotic"
        label = "超・大混戦型（4頭以上拮抗）"
        sub_strategy = "3連系見送り・単勝/ワイド少数買い"
        description = "4頭以上が団子状態の超混戦です。3連系の軸流しは見送り、単勝・ワイドの妙味馬のみを狙います。"

    return {
        "mode": mode,
        "label": label,
        "sub_strategy": sub_strategy,
        "description": description,
        "relative_threshold": relative_threshold,
        "axis_count": axis_count,
        "axis_horses": axis_horses,
        "top_ratios": top_ratios,
    }


def build_default_candidates_for_profile(
    horse_metrics: list[dict[str, Any]],
    profile: str,
    axis_info: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """
    具体的な複合馬券オッズが未入力のとき、軸頭数の自動判定（1〜3頭／超混戦）と
    リスク許容度に応じて参考買い目候補を自動生成する。
    2・3着確率には Benter 型着順減衰（delta2=0.85, delta3=0.75）を使用する。
    """
    if len(horse_metrics) < 3:
        return []

    if axis_info is None:
        axis_info = detect_axis_strategy(horse_metrics)

    fin_map = {int(h["number"]): float(h["final_win_prob"]) for h in horse_metrics}
    mkt_map = {int(h["number"]): float(h["market_win_prob"]) for h in horse_metrics}

    axis_mode = axis_info["mode"]
    axis_nums = [int(h["number"]) for h in axis_info["axis_horses"]]
    horse_by_num = {int(h["number"]): h for h in horse_metrics}
    axis_list = [horse_by_num[n] for n in axis_nums if n in horse_by_num]
    if not axis_list:
        axis_list = [horse_metrics[0]]

    axis1 = axis_list[0]
    axis2 = horse_metrics[1]
    candidates: list[dict[str, Any]] = []

    non_axis = [h for h in horse_metrics if int(h["number"]) not in set(axis_nums)]
    value_sorted = sorted(non_axis, key=lambda x: float(x.get("win_ev") or 0.0), reverse=True)

    # 超・大混戦型（4頭以上拮抗）は全コースで3連系軸流しを見送り、単勝・ワイドの高EV候補のみ生成
    if axis_mode == "chaotic":
        win_pool = axis_list[:4] + value_sorted[:2]
        seen_w: set[int] = set()
        for idx, h in enumerate(win_pool):
            num = int(h["number"])
            if num in seen_w or not h.get("win_odds"):
                continue
            seen_w.add(num)
            odds = float(h["win_odds"])
            ev = round(float(h["final_win_prob"]) * odds, 3)
            candidates.append(
                {
                    "ticket_type": "単勝",
                    "selection": f"{num} {h['horse_name']}",
                    "tier": "main" if idx < 2 else ("sub" if idx < 4 else "longshot"),
                    "estimated_prob": float(h["final_win_prob"]),
                    "odds": odds,
                    "estimated_ev": ev,
                    "reason": f"超混戦のため単勝切替（勝率{h['final_win_prob']*100:.1f}% / EV {ev:.2f}）",
                }
            )
        wide_pool = axis_list[:4] + value_sorted[:2]
        seen_wd: set[tuple[int, int]] = set()
        for i in range(len(wide_pool)):
            for j in range(i + 1, len(wide_pool)):
                n1, n2 = int(wide_pool[i]["number"]), int(wide_pool[j]["number"])
                key = (min(n1, n2), max(n1, n2))
                if key in seen_wd:
                    continue
                seen_wd.add(key)
                # ワイドの簡易確率近似（馬連確率の約 2.5 倍を上限 0.85 でクリップ）
                p_est = min(0.85, estimate_pair_prob_benter(fin_map, n1, n2) * 2.5)
                p_mkt = min(0.85, estimate_pair_prob_benter(mkt_map, n1, n2, delta2=1.0) * 2.5)
                est_odds = round(max(1.3, 0.775 / max(p_mkt, 1e-4)), 1)
                ev = round(p_est * est_odds, 3)
                candidates.append(
                    {
                        "ticket_type": "ワイド（参考オッズ）",
                        "selection": f"{key[0]}-{key[1]}",
                        "tier": "main" if i < 2 and j < 3 else "sub",
                        "estimated_prob": round(p_est, 5),
                        "odds": est_odds,
                        "estimated_ev": ev,
                        "reason": f"超混戦のためワイド切替（{wide_pool[i]['horse_name']}－{wide_pool[j]['horse_name']}）",
                    }
                )
        return candidates

    # 1〜3頭軸の通常・混戦コース別生成
    if profile == "conservative":
        # 軸候補（最大3頭）の単勝
        for idx, h in enumerate(axis_list[:3]):
            if h.get("win_odds"):
                odds = float(h["win_odds"])
                candidates.append(
                    {
                        "ticket_type": "単勝",
                        "selection": f"{h['number']} {h['horse_name']}",
                        "tier": "main" if idx == 0 else "sub",
                        "estimated_prob": h["final_win_prob"],
                        "odds": odds,
                        "estimated_ev": round(h["final_win_prob"] * odds, 3),
                        "reason": f"軸候補{idx+1}位（勝率{h['final_win_prob']*100:.1f}%）",
                    }
                )
        # 軸候補同士＋軸から相手への馬連
        partner_pool = axis_list[1:] + value_sorted[:4]
        seen_umaren: set[tuple[int, int]] = set()
        for a_idx, ax in enumerate(axis_list[:2]):
            for p_idx, partner in enumerate(partner_pool):
                n1, n2 = int(ax["number"]), int(partner["number"])
                if n1 == n2:
                    continue
                key = (min(n1, n2), max(n1, n2))
                if key in seen_umaren:
                    continue
                seen_umaren.add(key)
                p_est = estimate_pair_prob_benter(fin_map, n1, n2)
                p_mkt = estimate_pair_prob_benter(mkt_map, n1, n2, delta2=1.0)
                est_odds = round(max(1.5, 0.775 / max(p_mkt, 1e-4)), 1)
                ev = round(p_est * est_odds, 3)
                is_axis_pair = n2 in set(axis_nums)
                candidates.append(
                    {
                        "ticket_type": "馬連（参考オッズ）",
                        "selection": f"{key[0]}-{key[1]}",
                        "tier": "main" if (a_idx == 0 and (is_axis_pair or p_idx < 2)) else "sub",
                        "estimated_prob": round(p_est, 5),
                        "odds": est_odds,
                        "estimated_ev": ev,
                        "reason": f"軸{ax['number']}({ax['horse_name']})－相手{partner['number']}({partner['horse_name']})",
                    }
                )
    elif profile == "balanced":
        # 1〜3頭軸に応じた3連複候補を生成
        seen_trio: set[tuple[int, int, int]] = set()
        partner_pool = axis_list + value_sorted[:5]

        def add_trio(h_a: dict[str, Any], h_b: dict[str, Any], h_c: dict[str, Any], tier: str, reason: str) -> None:
            nums = tuple(sorted((int(h_a["number"]), int(h_b["number"]), int(h_c["number"]))))
            if len(set(nums)) < 3 or nums in seen_trio:
                return
            seen_trio.add(nums)
            p_est = estimate_trio_prob_benter(fin_map, nums[0], nums[1], nums[2])
            p_mkt = estimate_trio_prob_benter(mkt_map, nums[0], nums[1], nums[2], delta2=1.0, delta3=1.0)
            est_odds = round(max(2.0, 0.75 / max(p_mkt, 1e-4)), 1)
            ev = round(p_est * est_odds, 3)
            actual_tier = "longshot" if est_odds >= 55 and tier != "main" else tier
            candidates.append(
                {
                    "ticket_type": "3連複（参考オッズ）",
                    "selection": f"{nums[0]}-{nums[1]}-{nums[2]}",
                    "tier": actual_tier,
                    "estimated_prob": round(p_est, 5),
                    "odds": est_odds,
                    "estimated_ev": ev,
                    "reason": reason,
                }
            )

        if axis_mode == "triple_axis":
            # 3強ボックスを最優先本線にし、3強のうち2頭＋相手1頭を展開
            a1, a2, a3 = axis_list[0], axis_list[1], axis_list[2]
            add_trio(a1, a2, a3, "main", f"3強BOX（{a1['number']}-{a2['number']}-{a3['number']}）")
            for pair in ((a1, a2), (a1, a3), (a2, a3)):
                for opp in value_sorted[:4]:
                    tier = "main" if pair == (a1, a2) else "sub"
                    add_trio(pair[0], pair[1], opp, tier, f"3強2頭({pair[0]['number']},{pair[1]['number']})＋相手{opp['number']}")
            # 1頭軸＋高EV相手2頭の妙味枠
            for i in range(min(3, len(value_sorted))):
                for j in range(i + 1, min(4, len(value_sorted))):
                    add_trio(a1, value_sorted[i], value_sorted[j], "longshot", f"軸{a1['number']}＋高EV相手2頭")
        elif axis_mode == "dual_axis":
            a1, a2 = axis_list[0], axis_list[1]
            for opp in value_sorted[:5]:
                add_trio(a1, a2, opp, "main", f"W軸({a1['number']},{a2['number']})－相手{opp['number']}")
            for ax in (a1, a2):
                for i in range(min(3, len(value_sorted))):
                    for j in range(i + 1, min(4, len(value_sorted))):
                        add_trio(ax, value_sorted[i], value_sorted[j], "sub", f"片軸{ax['number']}＋相手2頭（裏目）")
        else:
            pool = [axis2] + value_sorted[:5]
            for i in range(len(pool)):
                for j in range(i + 1, len(pool)):
                    h2, h3 = pool[i], pool[j]
                    tier = "main" if axis2["number"] in (h2["number"], h3["number"]) else "sub"
                    add_trio(axis1, h2, h3, tier, f"軸{axis1['number']}({axis1['horse_name']})から相手{h2['number']},{h3['number']}")
    else:
        # aggressive：1〜3頭軸を1着列に置いた3連単候補を生成
        seen_tri: set[tuple[int, int, int]] = set()
        first_pool = axis_list[:3]
        second_pool = (axis_list + value_sorted[:3])[:5]
        third_pool = (axis_list + value_sorted[:4])[:6]

        for h1 in first_pool:
            for h2 in second_pool:
                if h1["number"] == h2["number"]:
                    continue
                for h3 in third_pool:
                    if h3["number"] in (h1["number"], h2["number"]):
                        continue
                    tri = (int(h1["number"]), int(h2["number"]), int(h3["number"]))
                    if tri in seen_tri:
                        continue
                    seen_tri.add(tri)
                    p_est = estimate_trifecta_prob_benter(fin_map, tri[0], tri[1], tri[2])
                    p_mkt = estimate_trifecta_prob_benter(mkt_map, tri[0], tri[1], tri[2], delta2=1.0, delta3=1.0)
                    est_odds = round(max(4.0, 0.725 / max(p_mkt, 1e-5)), 1)
                    ev = round(p_est * est_odds, 3)
                    in_axis_12 = (h1["number"] in axis_nums) and (h2["number"] in axis_nums or h2["number"] == axis2["number"])
                    if in_axis_12:
                        tier = "main"
                    elif h3["number"] in axis_nums or h3["number"] == axis2["number"]:
                        tier = "sub"
                    else:
                        tier = "longshot"
                    candidates.append(
                        {
                            "ticket_type": "3連単（参考オッズ）",
                            "selection": f"{tri[0]}→{tri[1]}→{tri[2]}",
                            "tier": tier,
                            "estimated_prob": round(p_est, 5),
                            "odds": est_odds,
                            "estimated_ev": ev,
                            "reason": f"1着軸{h1['number']}({h1['horse_name']})→2着{h2['number']}→3着{h3['number']}",
                        }
                    )

    return candidates


def build_formation_guide(
    allocations: list[dict[str, Any]],
    horse_metrics: list[dict[str, Any]],
    axis_info: dict[str, Any],
) -> list[dict[str, Any]]:
    """
    採用された買い目リストから、購入時に迷わない
    「1着（軸）／2着／3着」または「軸／相手」のフォーメーション早見表データを組み立てる。
    """
    if not allocations:
        return []

    horse_map = {int(h["number"]): h for h in horse_metrics}
    axis_num_set = {int(h["number"]) for h in axis_info.get("axis_horses", [])}

    def format_nums(nums: list[int]) -> list[dict[str, Any]]:
        ordered = sorted(set(nums), key=lambda n: -float(horse_map.get(n, {}).get("final_win_prob", 0.0)))
        return [
            {
                "number": n,
                "bracket": horse_map.get(n, {}).get("bracket"),
                "horse_name": str(horse_map.get(n, {}).get("horse_name", f"{n}番")),
            }
            for n in ordered
        ]

    # 券種ごとにグルーピングして列構成を抽出
    by_type: dict[str, list[dict[str, Any]]] = {}
    for alloc in allocations:
        t_type = str(alloc.get("ticket_type", "その他"))
        by_type.setdefault(t_type, []).append(alloc)

    guides: list[dict[str, Any]] = []
    for t_type, items in by_type.items():
        if "3連単" in t_type:
            col1, col2, col3 = [], [], []
            for it in items:
                parts = [int(p) for p in str(it.get("selection", "")).split("→") if p.strip().isdigit()]
                if len(parts) == 3:
                    col1.append(parts[0])
                    col2.append(parts[1])
                    col3.append(parts[2])
            guides.append(
                {
                    "ticket_type": t_type,
                    "ticket_count": len(items),
                    "columns": [
                        {"label": "1着（軸）", "horses": format_nums(col1)},
                        {"label": "2着候補", "horses": format_nums(col2)},
                        {"label": "3着候補", "horses": format_nums(col3)},
                    ],
                }
            )
        elif "3連複" in t_type:
            ax_col, opp_col, all_col = [], [], []
            for it in items:
                parts = [int(p) for p in str(it.get("selection", "")).split("-") if p.strip().isdigit()]
                for p in parts:
                    all_col.append(p)
                    if p in axis_num_set:
                        ax_col.append(p)
                    else:
                        opp_col.append(p)
            if ax_col and opp_col:
                cols = [
                    {"label": "1頭目（軸候補）", "horses": format_nums(ax_col)},
                    {"label": "2・3頭目（相手）", "horses": format_nums(opp_col)},
                ]
            else:
                cols = [{"label": "1〜3頭目（BOX構成）", "horses": format_nums(all_col)}]
            guides.append({"ticket_type": t_type, "ticket_count": len(items), "columns": cols})
        elif "馬連" in t_type or "ワイド" in t_type or "馬単" in t_type:
            sep = "→" if "→" in str(items[0].get("selection", "")) else "-"
            ax_col, opp_col, all_col = [], [], []
            for it in items:
                raw_sel = str(it.get("selection", "")).split("（")[0]
                parts = [int(p) for p in raw_sel.split(sep) if p.strip().isdigit()]
                for p in parts:
                    all_col.append(p)
                    if p in axis_num_set:
                        ax_col.append(p)
                    else:
                        opp_col.append(p)
            if ax_col and opp_col:
                cols = [
                    {"label": "軸候補", "horses": format_nums(ax_col)},
                    {"label": "相手候補", "horses": format_nums(opp_col)},
                ]
            else:
                cols = [{"label": "対象馬（BOX）", "horses": format_nums(all_col)}]
            guides.append({"ticket_type": t_type, "ticket_count": len(items), "columns": cols})
        else:
            # 単勝・複勝など
            win_nums = []
            for it in items:
                head = str(it.get("selection", "")).strip().split()[0]
                if head.isdigit():
                    win_nums.append(int(head))
            guides.append(
                {
                    "ticket_type": t_type,
                    "ticket_count": len(items),
                    "columns": [{"label": "購入対象", "horses": format_nums(win_nums)}],
                }
            )
    return guides


def get_next_budget_tier_min(budget_yen: int) -> int | None:
    """
    上限点数が実際に増える「次の予算帯の最小金額」を返す。
    すでに最上位の予算帯（10,100円以上）の場合は None を返す。
    """
    if budget_yen <= 3000:
        return 3100
    if budget_yen <= 10000:
        return 10100
    return None


def compute_budget_recommendation(
    eligible: list[dict[str, Any]],
    selected: list[dict[str, Any]],
    budget_yen: int,
    profile: str,
    rule: dict[str, Any],
    has_main_torigami: bool,
) -> dict[str, Any]:
    """
    指定予算内で「EV基準を満たす買い目の切り捨て」または「本線トリガミ」が発生したときに、
    本来のおすすめ予算（100円単位）と追加必要額・理由・増額非推奨警告を自動算出する。
    点数超過による増額は、実際に上限点数が上がる次の予算帯（3,100円／10,100円）を基準とし、
    同じ予算帯内での +100円 ループを防止する。
    """
    dropped_count = max(0, len(eligible) - len(selected))
    next_tier_min = get_next_budget_tier_min(budget_yen)
    can_expand_points = (dropped_count > 0) and (next_tier_min is not None)
    needs_more = can_expand_points or has_main_torigami

    if not needs_more:
        return {
            "needs_more_budget": False,
            "current_budget_yen": budget_yen,
            "recommended_budget_yen": budget_yen,
            "additional_yen": 0,
            "dropped_ev_count": dropped_count,
            "ideal_point_count": len(selected),
            "over_cap_warning": False,
            "reasons": [],
            "advice": f"現在の予算（{budget_yen:,}円）で無理なく最適な構成が組めています。",
        }

    reasons: list[str] = []
    if can_expand_points and next_tier_min is not None:
        next_rule = get_budget_tier_rules(next_tier_min, profile)
        next_max_points = min(len(eligible), int(next_rule["max_points"]))
        reasons.append(
            f"EV閾値（{rule['ev_threshold']:.2f}以上）を満たす買い目が {len(eligible)} 点ありますが、"
            f"現在予算帯の上限（{len(selected)} 点）により {dropped_count} 点を切り捨てています。"
            f"次の予算帯（{next_tier_min:,}円〜）へ上げると上限 {next_max_points} 点まで拡大できます。"
        )
    else:
        next_max_points = len(selected)

    if has_main_torigami:
        reasons.append("現在の予算では本線の買い目にトリガミ（払戻が投資額未満）が発生しています。")

    # 実際に次の予算帯で採用可能な理想点数で必要額を試算
    sorted_eligible = sorted(
        eligible,
        key=lambda x: (1 if x["tier"] == "main" else 0, float(x.get("estimated_ev") or 0.0), float(x["estimated_prob"])),
        reverse=True,
    )
    ideal_items = sorted_eligible[:next_max_points]

    base_floor = next_tier_min if (can_expand_points and next_tier_min is not None) else (budget_yen + 100)
    est_budget = max(base_floor, len(ideal_items) * 200)
    for _ in range(6):
        req_total = 0
        for item in ideal_items:
            odds = float(item["odds"])
            if item["tier"] == "main" and profile in ("conservative", "balanced") and odds > 1.25:
                req = int(math.ceil((est_budget / odds) / 100.0)) * 100
                req_total += max(200, req)
            elif item["tier"] == "main":
                req_total += 200
            else:
                req_total += 100
        next_budget = int(math.ceil(req_total / 100.0)) * 100
        if next_budget <= est_budget:
            est_budget = max(base_floor, next_budget)
            break
        est_budget = next_budget

    recommended_yen = max(base_floor, int(math.ceil(est_budget / 100.0)) * 100)
    additional_yen = recommended_yen - budget_yen
    cap_yen = int(budget_yen * MAX_RECOMMENDED_BUDGET_MULTIPLIER)
    over_cap_warning = recommended_yen > cap_yen

    benefits: list[str] = []
    if len(ideal_items) > len(selected):
        benefits.append(f"EV基準超の買い目を {len(selected)}点 → {len(ideal_items)}点 までカバー可能")
    if has_main_torigami:
        benefits.append("本線のトリガミを解消可能")
    benefit_text = "・".join(benefits) if benefits else "配分バランスを改善可能"

    if over_cap_warning:
        advice = (
            f"おすすめ予算（{recommended_yen:,}円）が現在予算の {MAX_RECOMMENDED_BUDGET_MULTIPLIER:.0f} 倍"
            f"（{cap_yen:,}円）を超えるため増額は非推奨です。現在の {budget_yen:,}円 厳選プランに絞るか、"
            f"見送りを検討してください。"
        )
    else:
        advice = (
            f"+{additional_yen:,}円（計 {recommended_yen:,}円）に増額すると、{benefit_text}です。"
            f"追加予算を出すか、現在の {budget_yen:,}円 厳選プランに絞るか判断してください。"
        )

    return {
        "needs_more_budget": True,
        "current_budget_yen": budget_yen,
        "recommended_budget_yen": recommended_yen,
        "additional_yen": additional_yen,
        "dropped_ev_count": dropped_count,
        "ideal_point_count": len(ideal_items),
        "over_cap_warning": over_cap_warning,
        "reasons": reasons,
        "advice": advice,
    }


def build_compact_strategy(
    horse_metrics: list[dict[str, Any]],
    axis_info: dict[str, Any],
    budget_yen: int = DEFAULT_BUDGET_YEN,
) -> dict[str, Any]:
    """
    混戦レース（軸が複数ある場合）の戦略②として、控除率が低く資金が分散しない
    「上位軸の割安単勝（1〜2点）」と「上位軸の馬連BOX（1〜3点）」を自動試算して返す。
    """
    axis_horses = axis_info.get("axis_horses", [])
    if len(axis_horses) < 2 or len(horse_metrics) < 2:
        return {"applicable": False, "summary": "一強型のため削ぎ落とし切替は不要です。", "win_picks": [], "umaren_box": []}

    fin_map = {int(h["number"]): float(h["final_win_prob"]) for h in horse_metrics}
    mkt_map = {int(h["number"]): float(h["market_win_prob"]) for h in horse_metrics}
    horse_by_num = {int(h["number"]): h for h in horse_metrics}

    # 1. 上位軸候補（最大4頭）から単勝EVが高い順に1〜2頭を抽出
    axis_full = [horse_by_num[int(a["number"])] for a in axis_horses if int(a["number"]) in horse_by_num]
    win_candidates = sorted(
        [h for h in axis_full if h.get("win_odds") and float(h["win_odds"]) > 0],
        key=lambda x: float(x.get("win_ev") or 0.0),
        reverse=True,
    )
    win_picks = [
        {
            "number": int(h["number"]),
            "bracket": h.get("bracket"),
            "horse_name": str(h["horse_name"]),
            "win_odds": float(h["win_odds"]),
            "final_win_prob": round(float(h["final_win_prob"]), 5),
            "win_ev": round(float(h.get("win_ev") or 0.0), 3),
            "recommended": float(h.get("win_ev") or 0.0) >= 1.0,
        }
        for h in win_candidates[:2]
    ]

    # 2. 上位軸（最大3頭）の馬連BOX（1〜3点）を試算
    box_horses = axis_full[:3]
    umaren_box: list[dict[str, Any]] = []
    for i in range(len(box_horses)):
        for j in range(i + 1, len(box_horses)):
            h1, h2 = box_horses[i], box_horses[j]
            n1, n2 = int(h1["number"]), int(h2["number"])
            p_est = estimate_pair_prob_benter(fin_map, n1, n2)
            p_mkt = estimate_pair_prob_benter(mkt_map, n1, n2, delta2=1.0)
            est_odds = round(max(1.5, 0.775 / max(p_mkt, 1e-4)), 1)
            ev = round(p_est * est_odds, 3)
            umaren_box.append(
                {
                    "selection": f"{min(n1, n2)}-{max(n1, n2)}",
                    "label": f"{h1['horse_name']}－{h2['horse_name']}",
                    "estimated_prob": round(p_est, 5),
                    "odds": est_odds,
                    "estimated_ev": ev,
                }
            )

    box_syn_odds = round(calculate_synthetic_odds([x["odds"] for x in umaren_box]), 2) if umaren_box else 0.0
    box_total_prob = round(sum(x["estimated_prob"] for x in umaren_box), 5)
    box_has_ev = any(x["estimated_ev"] >= 1.0 for x in umaren_box)
    win_has_ev = any(x["recommended"] for x in win_picks)

    if win_has_ev:
        top_w = win_picks[0]
        verdict = f"単勝1〜2点へ削ぎ落とし推奨（最有力：{top_w['number']}番 {top_w['horse_name']} / EV {top_w['win_ev']:.2f}）"
    elif box_has_ev and box_syn_odds >= 1.5:
        verdict = f"上位{len(box_horses)}頭の馬連BOX（{len(umaren_box)}点・合成オッズ {box_syn_odds:.2f}倍）へ削ぎ落とし検討"
    else:
        verdict = "上位軸の単勝・馬連BOXはいずれも EV 1.0 未満のため、無理に買わず『見送り（ケン）』または『シナリオ決め打ち』を推奨します。"

    return {
        "applicable": True,
        "axis_count": len(axis_horses),
        "budget_yen": budget_yen,
        "verdict": verdict,
        "win_picks": win_picks,
        "umaren_box": umaren_box,
        "umaren_box_synthetic_odds": box_syn_odds,
        "umaren_box_total_prob": box_total_prob,
    }


def build_horse_metrics_list(
    runners: list[dict[str, Any]],
    llm_probs: dict[int, float],
    market_probs: dict[int, float],
    final_probs: dict[int, float],
    scenario_scores: dict[str, dict[int, float]],
) -> list[dict[str, Any]]:
    """
    各出走馬の独自勝率・市場勝率・ブレンド勝率・単勝EV・判定ラベルを一覧化して勝率降順で返す。
    """
    horse_metrics: list[dict[str, Any]] = []
    for runner in runners:
        num = int(runner["number"])
        odds = runner.get("win_odds")
        p_llm = llm_probs.get(num, 0.0)
        p_mkt = market_probs.get(num, 0.0)
        p_fin = final_probs.get(num, 0.0)
        ev = round(p_fin * float(odds), 3) if odds and float(odds) > 0 else None

        if ev is None:
            ev_label = "未確認"
        elif ev >= 1.15:
            ev_label = "妙味大（狙い目）"
        elif ev >= 1.0:
            ev_label = "妙味あり"
        elif ev >= 0.85:
            ev_label = "適正圏"
        else:
            ev_label = "過剰人気（割引）"

        horse_metrics.append(
            {
                "bracket": runner["bracket"],
                "number": num,
                "horse_name": runner["horse_name"],
                "win_odds": odds,
                "popularity": runner.get("popularity"),
                "scenario_scores": {s_id: scenario_scores[s_id].get(num) for s_id in scenario_scores},
                "llm_win_prob": round(p_llm, 5),
                "market_win_prob": round(p_mkt, 5),
                "final_win_prob": round(p_fin, 5),
                "win_ev": ev,
                "ev_label": ev_label,
            }
        )
    horse_metrics.sort(key=lambda x: x["final_win_prob"], reverse=True)
    return horse_metrics


def allocate_bets_for_profile(
    bet_candidates: list[dict[str, Any]],
    budget_yen: int = DEFAULT_BUDGET_YEN,
    profile: str = DEFAULT_RISK_PROFILE,
    horse_metrics: list[dict[str, Any]] | None = None,
    axis_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    予算帯 × リスク許容度のルールに従い、ティア枠別採用・EV閾値フィルタ・
    本線トリガミ回避・押さえ上限管理・100円単位の端数調整・見送り判定を実行する。
    """
    if budget_yen < 100 or budget_yen % 100 != 0:
        raise ValueError("budget_yen は 100 円以上の 100 円単位で指定してください。")
    if profile not in RISK_PROFILES:
        raise ValueError(f"不正な risk_profile です: {profile}")

    rule = get_budget_tier_rules(budget_yen, profile)
    ev_threshold = float(rule["ev_threshold"])
    max_points = min(int(rule["max_points"]), budget_yen // 100)
    min_syn_odds = float(rule["min_synthetic_odds"])
    tier_ratios: dict[str, float] = rule["tier_ratios"]

    # 1. EV閾値を満たす買い目のみ抽出（conservative では大穴枠を不採用）
    eligible: list[dict[str, Any]] = []
    for raw in bet_candidates:
        odds = float(raw.get("odds", 0.0))
        if odds <= 0:
            continue
        tier = _normalize_tier(str(raw.get("tier") or raw.get("role") or "main"))
        if profile == "conservative" and tier == "longshot":
            continue
        ev = raw.get("estimated_ev")
        prob = raw.get("estimated_prob")
        if ev is None and prob is not None:
            ev = float(prob) * odds
        if ev is not None and float(ev) < ev_threshold:
            continue
        calc_prob = float(prob) if prob is not None else (
            round(float(ev) / odds, 5) if ev is not None else 0.0
        )
        # 安全コース（conservative）では的中率 3% 未満の大穴馬券を除外し、EV不足時は素直に見送りへ導く
        if profile == "conservative" and calc_prob < MIN_CONSERVATIVE_PROB:
            continue
        item = dict(raw)
        item["tier"] = tier
        item["odds"] = odds
        item["estimated_ev"] = round(float(ev), 3) if ev is not None else None
        item["estimated_prob"] = calc_prob
        eligible.append(item)

    if not eligible:
        return {
            "profile": profile,
            "profile_label": rule["label"],
            "recommended_tickets": rule["tickets"],
            "ev_threshold": ev_threshold,
            "max_points": max_points,
            "min_synthetic_odds": min_syn_odds,
            "decision": "SKIP",
            "skip_reason": (
                f"安全コースの条件（EV {ev_threshold:.2f}以上 かつ 推定的中率 {MIN_CONSERVATIVE_PROB*100:.0f}%以上）"
                f"を満たす堅実な買い目が1点もないため見送り（ケン）としました。"
                if profile == "conservative"
                else f"EV閾値（{ev_threshold:.2f}以上）を満たす買い目が1点もないため見送り（ケン）としました。"
            ),
            "total_allocated_yen": 0,
            "synthetic_odds_by_type": {},
            "has_main_torigami": False,
            "formation_guide": [],
            "budget_recommendation": {
                "needs_more_budget": False,
                "current_budget_yen": budget_yen,
                "recommended_budget_yen": budget_yen,
                "additional_yen": 0,
                "dropped_ev_count": 0,
                "ideal_point_count": 0,
                "over_cap_warning": False,
                "reasons": [],
                "advice": "EV閾値を満たす買い目がないため、予算増額は不要（見送り推奨）です。",
            },
            "allocations": [],
        }

    # 2. ティア枠ごとに採用（Optimizer's Curse 防止：本線は「的中率×EV」、大穴枠のみEV順）
    grouped: dict[str, list[dict[str, Any]]] = {"main": [], "sub": [], "longshot": []}
    for item in eligible:
        grouped[item["tier"]].append(item)

    grouped["main"].sort(key=lambda x: (x["estimated_prob"] * (x["estimated_ev"] or 1.0)), reverse=True)
    grouped["sub"].sort(key=lambda x: (x["estimated_ev"] or 0.0, x["estimated_prob"]), reverse=True)
    grouped["longshot"].sort(key=lambda x: (x["estimated_ev"] or 0.0), reverse=True)

    # 点数枠の割り当て
    selected: list[dict[str, Any]] = []
    quotas = {
        "main": max(1, round(max_points * tier_ratios["main"])),
        "sub": max(0, round(max_points * tier_ratios["sub"])),
        "longshot": max(0, round(max_points * tier_ratios["longshot"])),
    }
    for t_key in ("main", "sub", "longshot"):
        selected.extend(grouped[t_key][: quotas[t_key]])

    # 枠に空きがあれば残りからEV順に補充し、上限点数で確定
    selected_ids = {id(x) for x in selected}
    leftovers = [x for x in eligible if id(x) not in selected_ids]
    leftovers.sort(key=lambda x: (x["estimated_ev"] or 0.0), reverse=True)
    while len(selected) < max_points and leftovers:
        selected.append(leftovers.pop(0))
    selected = selected[:max_points]

    # 3. 券種ごとの合成オッズを算出（異種券種の誤合成を防止）
    odds_by_type: dict[str, list[float]] = {}
    for item in selected:
        t_name = str(item.get("ticket_type", "その他"))
        odds_by_type.setdefault(t_name, []).append(item["odds"])

    syn_by_type = {t_name: round(calculate_synthetic_odds(olist), 2) for t_name, olist in odds_by_type.items()}
    # 単一券種構成の場合に合成オッズ下限割れをチェック
    if len(syn_by_type) == 1:
        sole_syn = next(iter(syn_by_type.values()))
        if sole_syn < min_syn_odds:
            return {
                "profile": profile,
                "profile_label": rule["label"],
                "recommended_tickets": rule["tickets"],
                "ev_threshold": ev_threshold,
                "max_points": max_points,
                "min_synthetic_odds": min_syn_odds,
                "decision": "SKIP",
                "skip_reason": f"合成オッズが {sole_syn:.2f}倍 で下限（{min_syn_odds:.2f}倍）を下回るため見送り（ケン）としました。",
                "total_allocated_yen": 0,
                "synthetic_odds_by_type": syn_by_type,
                "has_main_torigami": sole_syn < 1.0,
                "formation_guide": [],
                "budget_recommendation": {
                    "needs_more_budget": False,
                    "current_budget_yen": budget_yen,
                    "recommended_budget_yen": budget_yen,
                    "additional_yen": 0,
                    "dropped_ev_count": 0,
                    "ideal_point_count": 0,
                    "over_cap_warning": False,
                    "reasons": [],
                    "advice": "合成オッズが下限を下回るため、予算増額ではなく見送りを推奨します。",
                },
                "allocations": [],
            }

    # 4. ティア比率＋本線トリガミ回避を考慮した 100 円単位配分
    # まず各買い目に最低 100 円を確保
    stakes = [100 for _ in selected]
    # ティアごとの理想予算を計算（存在するティアだけで比率再正規化）
    present_tiers = {item["tier"] for item in selected}
    ratio_sum = sum(tier_ratios[t] for t in present_tiers) or 1.0
    target_tier_budget = {t: (budget_yen * (tier_ratios[t] / ratio_sum)) for t in present_tiers}

    for t in present_tiers:
        idxs = [i for i, item in enumerate(selected) if item["tier"] == t]
        inv_sum = sum(1.0 / selected[i]["odds"] for i in idxs)
        for i in idxs:
            ideal = target_tier_budget[t] * ((1.0 / selected[i]["odds"]) / inv_sum)
            # 本線（conservative/balanced）は可能な範囲でトリガミ回避（stake * odds >= budget）を優先
            if t == "main" and profile in ("conservative", "balanced"):
                min_no_torigami = math.ceil((budget_yen / selected[i]["odds"]) / 100.0) * 100
                ideal = max(ideal, min_no_torigami)
            stakes[i] = max(100, int(round(ideal / 100.0)) * 100)

    # 押さえ・大穴の上限比率を厳守（衝突防止）
    for t_key, cap_key in (("sub", "sub_max_ratio"), ("longshot", "longshot_max_ratio")):
        cap_yen = int((budget_yen * float(rule[cap_key])) // 100) * 100
        t_idxs = [i for i, item in enumerate(selected) if item["tier"] == t_key]
        while t_idxs and sum(stakes[i] for i in t_idxs) > cap_yen:
            reducible = [i for i in t_idxs if stakes[i] > 100]
            if not reducible:
                break
            drop_i = max(reducible, key=lambda idx: stakes[idx])
            stakes[drop_i] -= 100

    # 端数調整：合計 === budget_yen に厳密一致させる
    def add_priority(idx: int) -> tuple[float, float]:
        if profile == "conservative":
            return (1.0 if selected[idx]["tier"] == "main" else 0.0, selected[idx]["estimated_prob"])
        return (float(selected[idx].get("estimated_ev") or 0.0), selected[idx]["estimated_prob"])

    while sum(stakes) < budget_yen:
        best_i = max(range(len(selected)), key=add_priority)
        stakes[best_i] += 100

    while sum(stakes) > budget_yen:
        reducible = [i for i in range(len(selected)) if stakes[i] > 100]
        if not reducible:
            break
        # 優先度の低い非本線から削る
        non_main = [i for i in reducible if selected[i]["tier"] != "main"]
        pool = non_main if non_main else reducible
        worst_i = min(pool, key=add_priority)
        stakes[worst_i] -= 100

    # 5. 最終テーブル組み立て（7列準拠）
    allocations: list[dict[str, Any]] = []
    has_main_torigami = False
    for item, stake in zip(selected, stakes):
        payout = round(stake * item["odds"])
        is_torigami = payout < budget_yen
        if item["tier"] == "main" and is_torigami:
            has_main_torigami = True
        allocations.append(
            {
                "ticket_type": item.get("ticket_type", "3連複"),
                "selection": item.get("selection", ""),
                "estimated_prob": round(item["estimated_prob"], 5),
                "odds": item["odds"],
                "estimated_ev": item["estimated_ev"],
                "tier": item["tier"],
                "tier_label": TIER_LABELS.get(item["tier"], item["tier"]),
                "stake_yen": stake,
                "ratio_pct": round((stake / budget_yen) * 100.0, 1),
                "expected_payout_yen": payout,
                "is_torigami": is_torigami,
                "reason": item.get("reason", ""),
            }
        )

    formation_guide = (
        build_formation_guide(allocations, horse_metrics or [], axis_info or {})
        if horse_metrics
        else []
    )
    budget_rec = compute_budget_recommendation(
        eligible=eligible,
        selected=selected,
        budget_yen=budget_yen,
        profile=profile,
        rule=rule,
        has_main_torigami=has_main_torigami,
    )

    return {
        "profile": profile,
        "profile_label": rule["label"],
        "recommended_tickets": rule["tickets"],
        "ev_threshold": ev_threshold,
        "max_points": max_points,
        "min_synthetic_odds": min_syn_odds,
        "decision": "BET",
        "skip_reason": "",
        "total_allocated_yen": sum(stakes),
        "synthetic_odds_by_type": syn_by_type,
        "has_main_torigami": has_main_torigami,
        "formation_guide": formation_guide,
        "budget_recommendation": budget_rec,
        "allocations": allocations,
    }


def allocate_bets(
    bet_candidates: list[dict[str, Any]],
    budget_yen: int = DEFAULT_BUDGET_YEN,
    min_synthetic_odds: float = 2.5,
    max_insurance_ratio: float = 0.20,
) -> dict[str, Any]:
    """後方互換用のラッパー関数（balanced プロファイルで配分を実行する）。"""
    return allocate_bets_for_profile(bet_candidates, budget_yen=budget_yen, profile="balanced")


def run_stage_b(
    race_dir: Path,
    budget_yen: int = DEFAULT_BUDGET_YEN,
    temperature: float = DEFAULT_TEMPERATURE,
    llm_weight: float = DEFAULT_LLM_WEIGHT,
    default_profile: str = DEFAULT_RISK_PROFILE,
) -> Path:
    """
    Stage B 全体を実行し、3 コース（conservative / balanced / aggressive）すべての
    買い目・傾斜配分を含む ev_and_allocation.json を保存する。
    """
    full_data = load_json(race_dir / "race_input_full.json")
    blind_eval = load_json(race_dir / "blind_evaluation.json")
    runners = full_data["runners"]

    # 1. シナリオ別の4軸合計スコアと独自勝率
    scenario_weights: dict[str, float] = {}
    scenario_scores: dict[str, dict[int, float]] = {}
    scenario_probs: dict[str, dict[int, float]] = {}

    for scenario in blind_eval.get("scenarios", []):
        s_id = str(scenario["id"])
        scenario_weights[s_id] = float(scenario.get("probability", 0.5))
        scores_map = {
            int(item["number"]): compute_total_score(item["scores"])
            for item in scenario.get("horse_evaluations", [])
        }
        scenario_scores[s_id] = scores_map
        scenario_probs[s_id] = softmax_probabilities(scores_map, temperature=temperature)

    # 2. 統合独自勝率・市場勝率・Benterブレンド勝率（＋複勝オッズがあれば3着内市場率も算出）
    llm_probs = combine_scenario_probabilities(scenario_probs, scenario_weights)
    market_probs = compute_market_probabilities(runners)
    place_market_probs = compute_place_market_probabilities(runners)
    final_probs = blend_probabilities_benter(llm_probs, market_probs, alpha=llm_weight)

    # 3. 統合版（A+B合算）の各馬メトリクスと軸判定
    horse_metrics = build_horse_metrics_list(runners, llm_probs, market_probs, final_probs, scenario_scores)
    if place_market_probs:
        for hm in horse_metrics:
            num = int(hm["number"])
            if num in place_market_probs:
                hm["market_place_prob"] = round(place_market_probs[num], 5)
    axis_strategy = detect_axis_strategy(horse_metrics)
    compact_strategy = build_compact_strategy(horse_metrics, axis_strategy, budget_yen=budget_yen)

    # 4. 統合版の 3 コース（conservative / balanced / aggressive）を同時生成
    custom_by_profile = blind_eval.get("bet_candidates_by_profile", {})
    custom_by_scenario = blind_eval.get("bet_candidates_by_scenario", {})
    bet_plans_by_profile: dict[str, Any] = {}

    for prof in ("conservative", "balanced", "aggressive"):
        if prof in custom_by_profile:
            cands = custom_by_profile[prof]
        elif custom_by_scenario:
            cands = [c for clist in custom_by_scenario.values() for c in clist]
        else:
            cands = build_default_candidates_for_profile(horse_metrics, prof, axis_info=axis_strategy)

        bet_plans_by_profile[prof] = allocate_bets_for_profile(
            cands,
            budget_yen=budget_yen,
            profile=prof,
            horse_metrics=horse_metrics,
            axis_info=axis_strategy,
        )

    # 5. 戦略③：各シナリオ単体へ割り切った「決め打ちプラン」を個別に算出
    scenario_plans: dict[str, Any] = {}
    for scenario in blind_eval.get("scenarios", []):
        s_id = str(scenario["id"])
        s_llm = scenario_probs[s_id]
        s_final = blend_probabilities_benter(s_llm, market_probs, alpha=llm_weight)
        s_metrics = build_horse_metrics_list(runners, s_llm, market_probs, s_final, {s_id: scenario_scores[s_id]})
        s_axis = detect_axis_strategy(s_metrics)
        s_compact = build_compact_strategy(s_metrics, s_axis, budget_yen=budget_yen)
        s_bet_plans: dict[str, Any] = {}
        for prof in ("conservative", "balanced", "aggressive"):
            s_cands = build_default_candidates_for_profile(s_metrics, prof, axis_info=s_axis)
            s_bet_plans[prof] = allocate_bets_for_profile(
                s_cands,
                budget_yen=budget_yen,
                profile=prof,
                horse_metrics=s_metrics,
                axis_info=s_axis,
            )
        scenario_plans[s_id] = {
            "id": s_id,
            "name": str(scenario.get("name", s_id)),
            "probability": float(scenario.get("probability", 0.5)),
            "condition": str(scenario.get("condition", "")),
            "axis_strategy": s_axis,
            "compact_strategy": s_compact,
            "top_horses": s_metrics[:5],
            "bet_plans": s_bet_plans,
        }

    output_payload = {
        "race_id": full_data["race_meta"]["race_id"],
        "race_name": full_data["race_meta"]["race_name"],
        "parameters": {
            "budget_yen": budget_yen,
            "default_risk_profile": default_profile,
            "temperature": temperature,
            "llm_weight_alpha": llm_weight,
            "market_weight": round(1.0 - llm_weight, 3),
        },
        "scenario_weights": scenario_weights,
        "probability_sum_check": {
            "llm_sum": round(sum(llm_probs.values()), 6),
            "market_sum": round(sum(market_probs.values()), 6),
            "final_sum": round(sum(final_probs.values()), 6),
        },
        "axis_strategy": axis_strategy,
        "compact_strategy": compact_strategy,
        "horse_metrics": horse_metrics,
        "bet_plans": bet_plans_by_profile,
        "scenario_plans": scenario_plans,
    }

    out_path = race_dir / "ev_and_allocation.json"
    save_json(out_path, output_payload)
    return out_path


def main() -> None:
    """コマンドライン引数を解析して Stage B を実行する。"""
    parser = argparse.ArgumentParser(
        description="確率校正・市場ブレンド・3リスクコース別のEV自動資金配分を実行します。"
    )
    parser.add_argument("race_dir", type=Path, help="レースデータフォルダのパス")
    parser.add_argument("--budget", type=int, default=DEFAULT_BUDGET_YEN, help="予算（円・100円単位）")
    parser.add_argument(
        "--risk-profile",
        choices=["conservative", "balanced", "aggressive"],
        default=DEFAULT_RISK_PROFILE,
        help="HTMLで初期表示するリスク許容度",
    )
    parser.add_argument("--temperature", type=float, default=DEFAULT_TEMPERATURE, help="ソフトマックス温度 T")
    parser.add_argument("--alpha", type=float, default=DEFAULT_LLM_WEIGHT, help="独自勝率の重み alpha")
    args = parser.parse_args()

    out_path = run_stage_b(
        race_dir=args.race_dir,
        budget_yen=args.budget,
        temperature=args.temperature,
        llm_weight=args.alpha,
        default_profile=args.risk_profile,
    )
    print(f"OK: 3コース分のEV・資金配分結果を保存しました -> {out_path}")


if __name__ == "__main__":
    main()
