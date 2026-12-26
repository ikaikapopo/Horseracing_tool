#!/usr/bin/env python3
"""
Phase 2：3段階タイミング更新（枠順確定 pre_entry → 前日 pre_day → 発走30〜60分前 pre_race）と
更新前後の差分比較（オッズ急変・馬体重±10kg警告・EV変化・買い目変化）を行うスクリプト。

使い方:
    python scripts/update_race_phase.py data/races/YYYY-MM-DD-sample-race --phase pre_race --patch inbox/pre_race_patch.json --budget 3000
    python scripts/update_race_phase.py data/races/YYYY-MM-DD-sample-race --phase pre_race --track-condition 良 --weather 晴
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

# scripts フォルダ内のモジュールをインポートできるようにする
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import calculate_ev_and_bets as calc

# 馬体重の大幅増減アラート閾値（±10kg以上）
WEIGHT_ALERT_THRESHOLD_KG = 10

PHASE_LABELS = {
    "pre_entry": "枠順確定（木・金曜）",
    "pre_day": "前日最終（土曜夜）",
    "pre_race": "発走直前（30〜60分前）",
}


def load_json(file_path: Path) -> dict[str, Any]:
    """UTF-8 の JSON ファイルを読み込んで辞書として返す。"""
    with file_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(file_path: Path, payload: dict[str, Any]) -> None:
    """辞書データを整形済み UTF-8 JSON として保存する。"""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def create_phase_snapshot(race_dir: Path, old_phase: str) -> Path:
    """
    更新前の race_input_full.json と ev_and_allocation.json を
    snapshots/<phase>_<timestamp>/ フォルダへ自動バックアップする。
    """
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    snap_dir = race_dir / "snapshots" / f"{old_phase}_{stamp}"
    snap_dir.mkdir(parents=True, exist_ok=True)
    for fname in ("race_input_full.json", "ev_and_allocation.json", "blind_evaluation.json"):
        src = race_dir / fname
        if src.exists():
            shutil.copy2(src, snap_dir / fname)
    return snap_dir


def apply_phase_patch(
    full_data: dict[str, Any],
    new_phase: str,
    patch_data: dict[str, Any] | None = None,
    track_condition: str | None = None,
    weather: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """
    race_input_full.json へ当日馬場・天候・直前オッズ・馬体重などの差分を反映し、
    馬体重が ±10kg 以上変動した馬の警告リストを返す。
    """
    updated = json.loads(json.dumps(full_data, ensure_ascii=False))
    meta = updated.setdefault("race_meta", {})
    meta["phase"] = new_phase

    patch = patch_data or {}
    patch_meta = patch.get("race_meta", {})
    if patch_meta.get("track_condition"):
        meta["track_condition"] = patch_meta["track_condition"]
    if patch_meta.get("weather"):
        meta["weather"] = patch_meta["weather"]
    if track_condition:
        meta["track_condition"] = track_condition
    if weather:
        meta["weather"] = weather

    # 出走馬ごとの差分（オッズ・人気・複勝オッズ・馬体重）を反映
    runner_patches: dict[int, dict[str, Any]] = {}
    for rp in patch.get("runners", []):
        if "number" in rp:
            runner_patches[int(rp["number"])] = rp

    weight_alerts: list[dict[str, Any]] = []
    for runner in updated.get("runners", []):
        num = int(runner["number"])
        rp = runner_patches.get(num)
        if not rp:
            continue
        for key in (
            "win_odds",
            "popularity",
            "place_odds",
            "place_odds_min",
            "place_odds_max",
            "body_weight",
            "body_weight_diff",
            "training_note",
        ):
            if key in rp and rp[key] is not None:
                runner[key] = rp[key]

        # 馬体重増減が ±10kg 以上なら警告リストへ追加
        diff_val = runner.get("body_weight_diff")
        if isinstance(diff_val, (int, float)) and abs(diff_val) >= WEIGHT_ALERT_THRESHOLD_KG:
            sign = "+" if diff_val > 0 else ""
            weight_alerts.append(
                {
                    "number": num,
                    "horse_name": runner["horse_name"],
                    "body_weight": runner.get("body_weight"),
                    "body_weight_diff": int(diff_val),
                    "message": f"{num}番 {runner['horse_name']}：{runner.get('body_weight', '?')}kg（{sign}{int(diff_val)}kg・大幅変動注意）",
                }
            )

    return updated, weight_alerts


def compute_phase_diff(
    before_ev: dict[str, Any] | None,
    after_ev: dict[str, Any],
    old_phase: str,
    new_phase: str,
    weight_alerts: list[dict[str, Any]],
    snapshot_dir: Path,
) -> dict[str, Any]:
    """
    更新前後の ev_and_allocation.json を比較し、オッズ急変・EV変化・買い目変化の
    差分サマリー辞書（phase_diff.json 用）を作成する。
    """
    odds_changes: list[dict[str, Any]] = []
    plan_changes: list[dict[str, Any]] = []

    if before_ev:
        before_by_num = {int(h["number"]): h for h in before_ev.get("horse_metrics", [])}
        for after_h in after_ev.get("horse_metrics", []):
            num = int(after_h["number"])
            old_h = before_by_num.get(num)
            if not old_h:
                continue
            old_odds = old_h.get("win_odds")
            new_odds = after_h.get("win_odds")
            old_ev = old_h.get("win_ev")
            new_ev = after_h.get("win_ev")
            if isinstance(old_odds, (int, float)) and isinstance(new_odds, (int, float)) and old_odds > 0:
                pct_change = round(((new_odds - old_odds) / old_odds) * 100.0, 1)
                ev_delta = round(float(new_ev) - float(old_ev), 3) if (isinstance(old_ev, (int, float)) and isinstance(new_ev, (int, float))) else 0.0
                if abs(pct_change) >= 5.0 or abs(ev_delta) >= 0.05:
                    odds_changes.append(
                        {
                            "number": num,
                            "horse_name": after_h["horse_name"],
                            "old_odds": old_odds,
                            "new_odds": new_odds,
                            "odds_change_pct": pct_change,
                            "old_ev": old_ev,
                            "new_ev": new_ev,
                            "ev_delta": ev_delta,
                        }
                    )
        odds_changes.sort(key=lambda x: abs(x["odds_change_pct"]), reverse=True)

        # コース別の買い目変化をチェック
        old_plans = before_ev.get("bet_plans", {})
        new_plans = after_ev.get("bet_plans", {})
        for prof in ("conservative", "balanced", "aggressive"):
            op = old_plans.get(prof, {})
            np = new_plans.get(prof, {})
            old_dec = op.get("decision", "-")
            new_dec = np.get("decision", "-")
            old_sels = [a.get("selection") for a in op.get("allocations", [])]
            new_sels = [a.get("selection") for a in np.get("allocations", [])]
            if old_dec != new_dec or old_sels != new_sels:
                plan_changes.append(
                    {
                        "profile": prof,
                        "profile_label": np.get("profile_label", prof),
                        "old_decision": old_dec,
                        "new_decision": new_dec,
                        "old_count": len(old_sels),
                        "new_count": len(new_sels),
                        "summary": f"{np.get('profile_label', prof)}：{old_dec}({len(old_sels)}点) → {new_dec}({len(new_sels)}点)",
                    }
                )

    return {
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "old_phase": old_phase,
        "old_phase_label": PHASE_LABELS.get(old_phase, old_phase),
        "new_phase": new_phase,
        "new_phase_label": PHASE_LABELS.get(new_phase, new_phase),
        "snapshot_dir": str(snapshot_dir.name),
        "weight_alerts": weight_alerts,
        "odds_changes": odds_changes[:8],
        "plan_changes": plan_changes,
    }


def run_phase_update(
    race_dir: Path,
    new_phase: str,
    patch_path: Path | None = None,
    track_condition: str | None = None,
    weather: str | None = None,
    budget_yen: int | None = None,
) -> Path:
    """
    スナップショット保存 → 差分反映 → Stage B再計算 → phase_diff.json 保存までを一括実行する。
    """
    full_path = race_dir / "race_input_full.json"
    ev_path = race_dir / "ev_and_allocation.json"

    full_data = load_json(full_path)
    before_ev = load_json(ev_path) if ev_path.exists() else None
    old_phase = str(full_data.get("race_meta", {}).get("phase", "pre_day"))

    # 1. バックアップ保存
    snap_dir = create_phase_snapshot(race_dir, old_phase)

    # 2. パッチ反映
    patch_data = load_json(patch_path) if patch_path and patch_path.exists() else None
    updated_full, weight_alerts = apply_phase_patch(
        full_data,
        new_phase=new_phase,
        patch_data=patch_data,
        track_condition=track_condition,
        weather=weather,
    )
    save_json(full_path, updated_full)

    # 3. 予算決定（未指定時は前回の予算を維持）
    effective_budget = (
        budget_yen
        if budget_yen is not None
        else int((before_ev or {}).get("parameters", {}).get("budget_yen", calc.DEFAULT_BUDGET_YEN))
    )

    # 4. Stage B 再実行
    calc.run_stage_b(race_dir=race_dir, budget_yen=effective_budget)
    after_ev = load_json(ev_path)

    # 5. 差分サマリー保存
    diff_payload = compute_phase_diff(
        before_ev=before_ev,
        after_ev=after_ev,
        old_phase=old_phase,
        new_phase=new_phase,
        weight_alerts=weight_alerts,
        snapshot_dir=snap_dir,
    )
    diff_path = race_dir / "phase_diff.json"
    save_json(diff_path, diff_payload)
    return diff_path


def main() -> None:
    """コマンドライン引数を解析して 3 段階フェーズ更新を実行する。"""
    parser = argparse.ArgumentParser(description="レースデータの3段階差分更新と前後比較を実行します。")
    parser.add_argument("race_dir", type=Path, help="レースデータフォルダのパス")
    parser.add_argument(
        "--phase",
        choices=["pre_entry", "pre_day", "pre_race"],
        required=True,
        help="更新後のフェーズ（枠順確定 / 前日 / 発走直前）",
    )
    parser.add_argument("--patch", type=Path, default=None, help="直前オッズ・馬体重などの差分 JSON パス")
    parser.add_argument("--track-condition", type=str, default=None, help="当日の公式馬場状態（良/稍重/重/不良）")
    parser.add_argument("--weather", type=str, default=None, help="当日の天候（晴/曇/雨など）")
    parser.add_argument("--budget", type=int, default=None, help="予算を上書きする場合に指定（円・100円単位）")
    args = parser.parse_args()

    diff_path = run_phase_update(
        race_dir=args.race_dir,
        new_phase=args.phase,
        patch_path=args.patch,
        track_condition=args.track_condition,
        weather=args.weather,
        budget_yen=args.budget,
    )
    print(f"OK: フェーズ更新と差分サマリーを保存しました -> {diff_path}")


if __name__ == "__main__":
    main()
