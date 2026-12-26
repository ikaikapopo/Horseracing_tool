#!/usr/bin/env python3
"""
入力データの検証・調査充実度監査・オッズの物理的遮断（Stage 0）を行うスクリプト。

前走1走だけ・過去10年傾向未調査などの「調査不足」のまま Stage A へ進むのを防ぎ、
さらにユーザー側がブラウザ上で「本当に調査したか／オッズを遮断したか」を一目で
確認できるよう、全頭ごとの監査ログと SHA-256 ハッシュを validation_summary.json に出力します。

使い方:
    python scripts/prepare_inputs.py data/races/YYYY-MM-DD-sample-race/race_input_full.json
    python scripts/prepare_inputs.py data/races/YYYY-MM-DD-sample-race/race_input_full.json --allow-incomplete
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

# オッズ遮断ファイル（race_input_blind.json）から物理的に削除するキー一覧
FORBIDDEN_RUNNER_KEYS = {
    "win_odds",
    "popularity",
    "place_odds_min",
    "place_odds_max",
    "market_implied_prob",
}

FORBIDDEN_TOP_KEYS = {
    "public_sentiment",
    "odds_data",
}

REQUIRED_TOP_KEYS = ["race_meta", "runners", "historical_trends"]
REQUIRED_RUNNER_KEYS = ["bracket", "number", "horse_name", "sex_age", "jockey"]

# 調査を怠らないための必須品質チェック項目
MIN_RECENT_RACES = 3
REQUIRED_TREND_KEYS = [
    "period",
    "popularity_rule",
    "bracket_rule",
    "running_style_rule",
    "rotation_rule",
    "age_rule",
    "bloodline_rule",
]


def load_json(file_path: Path) -> dict[str, Any]:
    """UTF-8 の JSON ファイルを読み込んで辞書として返す。"""
    with file_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(file_path: Path, payload: dict[str, Any]) -> None:
    """辞書データを読みやすい整形済み UTF-8 JSON として保存する。"""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def compute_file_sha256(file_path: Path) -> str:
    """指定ファイルの SHA-256 ハッシュ（先頭16桁）を計算して返す。"""
    digest = hashlib.sha256(file_path.read_bytes()).hexdigest()
    return digest[:16]


def validate_race_input(data: dict[str, Any], strict: bool = True) -> dict[str, Any]:
    """
    race_input_full.json の必須項目・馬番重複・調査充実度（過去3走以上・血統・過去10年傾向6項目）を検査し、
    HTML レポートの監査パネルに表示する全頭チェック結果を返す。
    """
    errors: list[str] = []
    research_gaps: list[str] = []
    warnings: list[str] = []
    missing_fields: set[str] = set()

    # 1. トップレベル必須キーの確認
    for key in REQUIRED_TOP_KEYS:
        if key not in data:
            errors.append(f"必須キー '{key}' が見つかりません。")

    if errors:
        raise ValueError("入力データ検証エラー:\n" + "\n".join(errors))

    # 2. レース概要の未確認項目チェック
    race_meta = data.get("race_meta", {})
    for field in ["track_condition", "weather", "distance_m", "course", "surface"]:
        value = race_meta.get(field)
        if value in (None, "", "未確認"):
            missing_fields.add(f"race_meta.{field}")

    # 3. 過去10年傾向（7キー）の調査充実度チェック
    trends = data.get("historical_trends", {})
    trend_checks: dict[str, bool] = {}
    missing_trend_keys: list[str] = []
    for k in REQUIRED_TREND_KEYS:
        ok = bool(trends.get(k)) and str(trends.get(k)).strip() not in ("", "未確認")
        trend_checks[k] = ok
        if not ok:
            missing_trend_keys.append(k)

    if missing_trend_keys:
        research_gaps.append(
            f"過去傾向（historical_trends）の未調査項目があります: {', '.join(missing_trend_keys)}"
        )

    # 4. 出走馬リストの検証（頭数・必須項目・馬番重複・過去3走以上・血統・全頭監査）
    runners = data.get("runners", [])
    if not isinstance(runners, list) or len(runners) < 2:
        errors.append("runners は 2 頭以上のリストである必要があります。")

    seen_numbers: set[int] = set()
    short_history_horses: list[str] = []
    missing_pedigree_horses: list[str] = []
    per_horse_audit: list[dict[str, Any]] = []
    total_checks = 0
    passed_checks = 0

    for idx, runner in enumerate(runners, start=1):
        for r_key in REQUIRED_RUNNER_KEYS:
            if r_key not in runner or runner[r_key] in (None, ""):
                errors.append(f"{idx}頭目の必須項目 '{r_key}' が欠損しています。")

        horse_num = runner.get("number")
        horse_name = str(runner.get("horse_name", f"{idx}頭目"))
        if isinstance(horse_num, int):
            if horse_num in seen_numbers:
                errors.append(f"馬番 {horse_num} が重複しています。")
            seen_numbers.add(horse_num)

        # 過去走チェック（キャリア3戦未満の明示フラグ career_under_3=True 以外は最低3走必須）
        recent = runner.get("recent_races", [])
        recent_count = len(recent) if isinstance(recent, list) else 0
        is_young_career = bool(runner.get("career_under_3", False))
        history_ok = recent_count >= MIN_RECENT_RACES or is_young_career
        total_checks += 1
        if history_ok:
            passed_checks += 1
        else:
            short_history_horses.append(f"{horse_num}番{horse_name}({recent_count}走)")

        # 血統（父・母父）チェック
        total_checks += 1
        sire = str(runner.get("sire") or "").strip()
        dam_sire = str(runner.get("dam_sire") or "").strip()
        pedigree_ok = bool(sire and dam_sire and sire != "未確認" and dam_sire != "未確認")
        if pedigree_ok:
            passed_checks += 1
        else:
            missing_pedigree_horses.append(f"{horse_num}番{horse_name}")

        # 調教・馬体重・オッズの確認
        body_weight = str(runner.get("body_weight") or "").strip()
        body_weight_ok = bool(body_weight and body_weight != "未確認")
        if not body_weight_ok:
            missing_fields.add("runners.body_weight")

        training_note = str(runner.get("training_note") or "").strip()
        training_ok = bool(training_note and training_note != "未確認")
        if not training_ok:
            missing_fields.add("runners.training_note")

        if runner.get("win_odds") is None:
            warnings.append(f"馬番 {horse_num}（{horse_name}）の単勝オッズが未設定です。")

        per_horse_audit.append(
            {
                "number": horse_num,
                "horse_name": horse_name,
                "recent_race_count": recent_count,
                "history_ok": history_ok,
                "pedigree_text": f"{sire} × {dam_sire}" if pedigree_ok else "未取得",
                "pedigree_ok": pedigree_ok,
                "training_ok": training_ok,
                "body_weight_text": body_weight if body_weight_ok else "未確認",
                "body_weight_ok": body_weight_ok,
                "all_required_ok": history_ok and pedigree_ok,
            }
        )

    if short_history_horses:
        research_gaps.append(
            f"過去走が {MIN_RECENT_RACES} 走未満の馬があります（馬柱3〜5走を取得してください）: "
            + ", ".join(short_history_horses[:6])
            + (" ほか" if len(short_history_horses) > 6 else "")
        )

    if missing_pedigree_horses:
        research_gaps.append(
            "血統（sire / dam_sire）が未取得の馬があります: "
            + ", ".join(missing_pedigree_horses[:6])
            + (" ほか" if len(missing_pedigree_horses) > 6 else "")
        )

    total_checks += len(REQUIRED_TREND_KEYS)
    passed_checks += len(REQUIRED_TREND_KEYS) - len(missing_trend_keys)
    completeness_pct = round((passed_checks / total_checks) * 100.0, 1) if total_checks > 0 else 0.0

    if errors:
        raise ValueError("入力データ検証エラー:\n" + "\n".join(errors))

    if strict and research_gaps:
        raise ValueError(
            "調査品質ゲートエラー（調査不足のため Stage A へ進めません）:\n- "
            + "\n- ".join(research_gaps)
            + f"\n（現在の調査充実度: {completeness_pct}% ／ 暫定実行したい場合のみ --allow-incomplete を指定してください）"
        )

    dq = data.get("data_quality", {})
    gate_status = "PASS" if not research_gaps else "INCOMPLETE_WARNING"

    return {
        "valid": True,
        "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "strict_mode": strict,
        "gate_status": gate_status,
        "runner_count": len(runners),
        "completeness_pct": completeness_pct,
        "acquisition_method": dq.get("acquisition_method", "未記録"),
        "source_urls": dq.get("source_urls", []),
        "trend_checks": trend_checks,
        "per_horse_audit": per_horse_audit,
        "research_gaps": research_gaps,
        "missing_fields": sorted(missing_fields),
        "warnings": warnings,
    }


def strip_odds_for_blind(full_data: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """
    フェーズ 1〜3（Stage A）でのアンカリングバイアスを物理的に防ぐため、
    オッズ・人気・市場支持に関するキーをすべて除去したコピーと除去件数を返す。
    """
    blind_data = copy.deepcopy(full_data)
    stripped_count = 0

    for top_key in FORBIDDEN_TOP_KEYS:
        if top_key in blind_data:
            blind_data.pop(top_key, None)
            stripped_count += 1

    for runner in blind_data.get("runners", []):
        for runner_key in FORBIDDEN_RUNNER_KEYS:
            if runner_key in runner:
                runner.pop(runner_key, None)
                stripped_count += 1

    blind_data["_blind_mode"] = {
        "odds_stripped": True,
        "stripped_field_count": stripped_count,
        "note": "Stage A専用データ。オッズ・人気・市場支持情報は物理的に除去済みです。",
    }
    return blind_data, stripped_count


def verify_no_odds_leak(blind_data: dict[str, Any]) -> None:
    """
    生成したブラインドデータに禁止キーが残っていないか自己検証する。
    1つでも残っていれば RuntimeError を送出して処理を止める。
    """
    for top_key in FORBIDDEN_TOP_KEYS:
        if top_key in blind_data:
            raise RuntimeError(f"オッズ遮断検証エラー: トップキー '{top_key}' が残存しています。")

    for runner in blind_data.get("runners", []):
        for runner_key in FORBIDDEN_RUNNER_KEYS:
            if runner_key in runner:
                raise RuntimeError(
                    f"オッズ遮断検証エラー: 馬番 {runner.get('number')} に '{runner_key}' が残存しています。"
                )


def process_race_input(input_path: Path, strict: bool = True) -> tuple[Path, Path]:
    """
    メイン処理：検証（＋調査品質ゲート） → ブラインドJSON生成 → 漏洩チェック → ハッシュ記録・保存を実行する。
    """
    full_data = load_json(input_path)
    summary = validate_race_input(full_data, strict=strict)

    blind_data, stripped_count = strip_odds_for_blind(full_data)
    verify_no_odds_leak(blind_data)

    race_dir = input_path.parent
    blind_path = race_dir / "race_input_blind.json"
    summary_path = race_dir / "validation_summary.json"

    save_json(blind_path, blind_data)

    # オッズ物理遮断の証拠（除去件数＋SHA-256ハッシュ）をサマリーへ刻印
    summary["blind_audit"] = {
        "odds_stripped": True,
        "stripped_field_count": stripped_count,
        "blind_file_sha256": compute_file_sha256(blind_path),
    }
    save_json(summary_path, summary)
    return blind_path, summary_path


def main() -> None:
    """コマンドライン引数を解析して入力準備を実行する。"""
    parser = argparse.ArgumentParser(
        description="race_input_full.json の調査充実度を検証し、オッズを物理除去した race_input_blind.json を生成します。"
    )
    parser.add_argument("input_json", type=Path, help="race_input_full.json のパス")
    parser.add_argument(
        "--allow-incomplete",
        action="store_true",
        help="過去走3走未満や血統・過去傾向欠損があっても警告のみで続行する（HTMLレポートに赤警告バナーが出ます）",
    )
    args = parser.parse_args()

    blind_path, summary_path = process_race_input(args.input_json, strict=not args.allow_incomplete)
    summary = load_json(summary_path)
    print(f"OK: 判定={summary['gate_status']} ／ 調査充実度={summary['completeness_pct']}%")
    print(f"OK: オッズ遮断={summary['blind_audit']['stripped_field_count']}項目除去 (SHA256:{summary['blind_audit']['blind_file_sha256']})")
    print(f"OK: ブラインド入力を生成しました -> {blind_path}")
    print(f"OK: 検証サマリーを保存しました -> {summary_path}")


if __name__ == "__main__":
    main()
