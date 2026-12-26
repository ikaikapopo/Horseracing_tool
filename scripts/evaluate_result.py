#!/usr/bin/env python3
"""
レース確定後の答え合わせ・検証スクリプト（市場のみ vs 独自のみ vs ブレンド版）。

Log-loss（対数損失）と Brier スコアを用いて、「LLM の独自採点が市場オッズより
予測精度を改善したか、それともノイズだったか」を定量評価し、履歴ファイルへ蓄積します。

使い方:
    python scripts/evaluate_result.py data/races/YYYY-MM-DD-sample-race --winner 1 --win-payout 460
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any


def load_json(file_path: Path) -> Any:
    """UTF-8 の JSON ファイルを読み込む。"""
    with file_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(file_path: Path, payload: Any) -> None:
    """データを整形済み UTF-8 JSON として保存する。"""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def compute_log_loss(prob_map: dict[int, float], winner_num: int) -> float:
    """
    1着馬に対する Log-loss（負の対数尤度）を計算する。
    値が小さいほど「勝ち馬に高い確率を付けられていた（予測精度が高い）」ことを示す。
    """
    eps = 1e-9
    p_win = max(min(prob_map.get(winner_num, eps), 1.0 - eps), eps)
    return round(-math.log(p_win), 5)


def compute_brier_score(prob_map: dict[int, float], winner_num: int) -> float:
    """
    全出走馬の予測確率と実結果（1着=1.0, その他=0.0）の二乗誤差平均（Brier スコア）を計算する。
    値が小さいほど確率の校正精度が高い。
    """
    if not prob_map:
        return 0.0
    squared_errors = [
        (prob - (1.0 if num == winner_num else 0.0)) ** 2
        for num, prob in prob_map.items()
    ]
    return round(sum(squared_errors) / len(squared_errors), 6)


def evaluate_race(
    race_dir: Path,
    winner_num: int,
    win_payout_per_100: int = 0,
    actual_payout_yen: int = 0,
    actual_stake_yen: int = 0,
    history_path: Path = Path("data/history/results.json"),
) -> dict[str, Any]:
    """
    ev_and_allocation.json と確定1着馬番を照合し、3モデルの精度比較と履歴追記を行う。
    """
    ev_data = load_json(race_dir / "ev_and_allocation.json")
    metrics = ev_data.get("horse_metrics", [])

    llm_probs = {int(m["number"]): float(m["llm_win_prob"]) for m in metrics}
    mkt_probs = {int(m["number"]): float(m["market_win_prob"]) for m in metrics}
    fin_probs = {int(m["number"]): float(m["final_win_prob"]) for m in metrics}

    if winner_num not in fin_probs:
        raise ValueError(f"指定された1着馬番 {winner_num} が ev_and_allocation.json に存在しません。")

    # 3モデル（市場のみ・独自のみ・ブレンド版）の Log-loss と Brier スコアを算出
    ll_market = compute_log_loss(mkt_probs, winner_num)
    ll_llm = compute_log_loss(llm_probs, winner_num)
    ll_blend = compute_log_loss(fin_probs, winner_num)

    bs_market = compute_brier_score(mkt_probs, winner_num)
    bs_llm = compute_brier_score(llm_probs, winner_num)
    bs_blend = compute_brier_score(fin_probs, winner_num)

    # 市場単独と比べてブレンド版の Log-loss が改善したか（負の値なら改善）
    ll_diff_vs_market = round(ll_blend - ll_market, 5)
    beat_market = ll_blend < ll_market

    # ブレンド最上位馬の単勝シミュレーション（100円均等買い）
    top_horse = metrics[0]
    top_hit = int(top_horse["number"]) == winner_num
    roi_pct = round((actual_payout_yen / actual_stake_yen) * 100.0, 1) if actual_stake_yen > 0 else None

    record = {
        "evaluated_at": datetime.now().isoformat(timespec="seconds"),
        "race_id": ev_data.get("race_id", race_dir.name),
        "race_name": ev_data.get("race_name", ""),
        "winner_number": winner_num,
        "win_payout_per_100": win_payout_per_100,
        "top_predicted_number": int(top_horse["number"]),
        "top_predicted_name": top_horse["horse_name"],
        "top_predicted_hit": top_hit,
        "log_loss": {
            "market_only": ll_market,
            "llm_only": ll_llm,
            "blended": ll_blend,
            "blend_minus_market": ll_diff_vs_market,
            "beat_market": beat_market,
        },
        "brier_score": {
            "market_only": bs_market,
            "llm_only": bs_llm,
            "blended": bs_blend,
        },
        "betting_summary": {
            "stake_yen": actual_stake_yen,
            "payout_yen": actual_payout_yen,
            "roi_pct": roi_pct,
        },
    }

    # レースフォルダへ個別検証結果を保存
    save_json(race_dir / "evaluation_result.json", record)

    # 履歴ファイルへ追記（同一 race_id があれば上書き更新）
    history: list[dict[str, Any]] = load_json(history_path) if history_path.exists() else []
    history = [h for h in history if h.get("race_id") != record["race_id"]]
    history.append(record)
    save_json(history_path, history)

    return record


def main() -> None:
    """コマンドライン引数を解析して答え合わせを実行する。"""
    parser = argparse.ArgumentParser(description="レース結果を登録し、市場オッズとの予測精度（Log-loss等）を比較します。")
    parser.add_argument("race_dir", type=Path, help="レースデータフォルダのパス")
    parser.add_argument("--winner", type=int, required=True, help="確定1着の馬番")
    parser.add_argument("--win-payout", type=int, default=0, help="1着馬の単勝払戻金（100円あたり）")
    parser.add_argument("--stake", type=int, default=0, help="実投資額または紙上投資額（円）")
    parser.add_argument("--payout", type=int, default=0, help="実払戻額または紙上払戻額（円）")
    args = parser.parse_args()

    rec = evaluate_race(
        race_dir=args.race_dir,
        winner_num=args.winner,
        win_payout_per_100=args.win_payout,
        actual_stake_yen=args.stake,
        actual_payout_yen=args.payout,
    )
    ll = rec["log_loss"]
    verdict = "市場より改善（勝ち）" if ll["beat_market"] else "市場より悪化（負け）"
    print(f"=== 検証結果：{rec['race_name']}（1着：馬番 {rec['winner_number']}）===")
    print(f"Log-loss | 市場のみ: {ll['market_only']} | 独自のみ: {ll['llm_only']} | ブレンド: {ll['blended']} -> {verdict}")
    print(f"最上位評価馬: {rec['top_predicted_number']} {rec['top_predicted_name']} ({'的中' if rec['top_predicted_hit'] else '不的中'})")


if __name__ == "__main__":
    main()
