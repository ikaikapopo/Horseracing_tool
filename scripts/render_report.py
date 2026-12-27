#!/usr/bin/env python3
"""
Stage C：html-publisher 公式テンプレート（research-report.html / スイス・テクニカルマニュアル方針）
に準拠した自己完結型 HTML 予想レポートを生成するスクリプト。

2カラム構成（左スティッキー目次 01〜07 ＋ 右メインカラム）、余白重視のフラット設計、
予想の思考プロセス（読み物）、混戦3戦略、3コース別フォーメーション早見表、
おすすめ予算提案、および調査エビデンス（自動監査パネル）を備えています。

使い方:
    python scripts/render_report.py data/races/YYYY-MM-DD-sample-race
"""

from __future__ import annotations

import argparse
import html
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
# yomiyasu_lint.py の探索候補（単体導入を優先し、キット併用も自動検出）
YOMIYASU_LINT_CANDIDATES = [
    ROOT_DIR / ".agents" / "skills" / "yomiyasu" / "skills" / "yomiyasu" / "scripts" / "yomiyasu_lint.py",
    ROOT_DIR / "antigravity-research-kit" / ".agents" / "skills" / "yomiyasu" / "skills" / "yomiyasu" / "scripts" / "yomiyasu_lint.py",
]
PORTAL_REPORTS_DIR = ROOT_DIR / "antigravity-research-kit" / "reports"
PORTAL_MANIFEST_PATH = PORTAL_REPORTS_DIR / "manifest.js"

# 過去傾向チェック項目の日本語ラベル
TREND_LABELS = {
    "period": "集計期間",
    "popularity_rule": "人気傾向",
    "bracket_rule": "枠順傾向",
    "running_style_rule": "脚質傾向",
    "rotation_rule": "ローテ傾向",
    "age_rule": "年齢傾向",
    "bloodline_rule": "血統傾向",
}

# 上位5頭に割り当てる予想印と名称
TOP_MARKS = [
    ("◎", "本命"),
    ("○", "対抗"),
    ("▲", "単穴"),
    ("☆", "連下"),
    ("△", "押さえ"),
]

# JRA公式の枠番カラー（背景色, 文字色, 枠線色）
WAKU_COLORS: dict[int, tuple[str, str, str]] = {
    1: ("#FFFFFF", "#0F172A", "#CBD5E1"),
    2: ("#1E293B", "#FFFFFF", "#1E293B"),
    3: ("#DC2626", "#FFFFFF", "#DC2626"),
    4: ("#2563EB", "#FFFFFF", "#2563EB"),
    5: ("#EAB308", "#0F172A", "#CA8A04"),
    6: ("#16A34A", "#FFFFFF", "#16A34A"),
    7: ("#EA580C", "#FFFFFF", "#EA580C"),
    8: ("#EC4899", "#FFFFFF", "#DB2777"),
}


def load_json(file_path: Path) -> dict[str, Any]:
    """UTF-8 の JSON ファイルを読み込んで辞書として返す。"""
    with file_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def esc(value: Any) -> str:
    """HTML エスケープ済みの安全な文字列を返す。"""
    if value is None:
        return "-"
    return html.escape(str(value))


def waku_badge_html(bracket: Any, number: Any = None) -> str:
    """JRA 公式の枠色で装飾された枠番（または馬番付き）バッジ HTML を返す。"""
    try:
        b_int = int(bracket)
    except (TypeError, ValueError):
        b_int = 0
    bg, fg, bd = WAKU_COLORS.get(b_int, ("#F1F5F9", "#0F172A", "#CBD5E1"))
    text = f"{b_int}枠 {number}番" if number is not None else f"{b_int}"
    return (
        f"<span class='waku-badge' style='background:{bg};color:{fg};border-color:{bd};'>"
        f"{esc(text)}</span>"
    )


def run_yomiyasu_lint(prose_markdown: str) -> dict[str, Any]:
    """
    プロジェクト内の yomiyasu_lint.py を標準入力経由で実行して日本語表現・書式の機械チェックを行う。
    ツールが見つからない場合は未実行として安全に返す。
    """
    lint_script = next((p for p in YOMIYASU_LINT_CANDIDATES if p.exists()), None)
    if lint_script is None:
        return {"executed": False, "summary": "yomiyasu_lint.py が未配置のため未実行", "issue_count": None}

    try:
        proc = subprocess.run(
            [sys.executable, str(lint_script), "--doc-type", "article", "--reader", "general", "--json", "-"],
            input=prose_markdown,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        if proc.returncode in (0, 1) and proc.stdout.strip():
            parsed = json.loads(proc.stdout)
            counts = parsed.get("counts", {})
            err = int(counts.get("error", 0))
            warn = int(counts.get("warn", 0))
            info = int(counts.get("info", 0))
            return {
                "executed": True,
                "issue_count": err + warn + info,
                "error": err,
                "warn": warn,
                "info": info,
                "summary": f"全文yomiyasu実行済（error {err} / warn {warn} / info {info}）",
            }
        return {"executed": False, "summary": f"yomiyasu実行エラー(code={proc.returncode})", "issue_count": None}
    except Exception as exc:
        return {"executed": False, "summary": f"yomiyasu実行例外: {exc}", "issue_count": None}


def register_to_portal_manifest(
    race_id: str,
    race_name: str,
    summary_text: str,
    report_filename: str,
    race_date: str,
    source_url: str,
    category: str = "競馬予想レポート",
    tags: list[str] | None = None,
) -> bool:
    """
    html-publisher 規約に従い、antigravity-research-kit/reports/manifest.js の先頭へ
    新規予想レポートを安全に登録する（同一 id があれば重複登録しない）。
    """
    if not PORTAL_MANIFEST_PATH.exists():
        return False

    text = PORTAL_MANIFEST_PATH.read_text(encoding="utf-8")
    if f'id: "{race_id}"' in text:
        return True

    tag_list = tags or ["競馬予想", "オッズ遮断", "監査パネル付"]
    entry = (
        "  {\n"
        f'    id: {json.dumps(race_id, ensure_ascii=False)},\n'
        f'    title: {json.dumps(f"{race_name} 予想レポート", ensure_ascii=False)},\n'
        f'    summary: {json.dumps(summary_text, ensure_ascii=False)},\n'
        f'    file: {json.dumps(f"reports/{report_filename}", ensure_ascii=False)},\n'
        '    mode: "deep",\n'
        f'    category: {json.dumps(category, ensure_ascii=False)},\n'
        f'    tags: {json.dumps(tag_list, ensure_ascii=False)},\n'
        f'    date: {json.dumps(race_date, ensure_ascii=False)},\n'
        f'    sourceUrl: {json.dumps(source_url, ensure_ascii=False)}\n'
        "  },\n"
    )

    for marker in ("window.REPORT_MANIFEST = [\r\n", "window.REPORT_MANIFEST = [\n"):
        if marker in text:
            updated = text.replace(marker, marker + entry, 1)
            PORTAL_MANIFEST_PATH.write_text(updated, encoding="utf-8", newline="\n")
            return True
    return False


def build_phase_diff_html(phase_diff: dict[str, Any]) -> str:
    """
    3段階更新（枠順確定→前日→直前）が行われた場合のみ、
    馬体重±10kg警告・オッズ急変・EV変化・買い目変化をまとめた差分パネル HTML を生成する。
    """
    if not phase_diff:
        return ""

    old_lbl = str(phase_diff.get("old_phase_label", phase_diff.get("old_phase", "")))
    new_lbl = str(phase_diff.get("new_phase_label", phase_diff.get("new_phase", "")))
    updated_at = str(phase_diff.get("updated_at", ""))
    weight_alerts = phase_diff.get("weight_alerts", [])
    odds_changes = phase_diff.get("odds_changes", [])
    plan_changes = phase_diff.get("plan_changes", [])

    parts: list[str] = [
        f"<div class='callout callout-info'>"
        f"<div class='callout-title'>フェーズ差分アップデート：{esc(old_lbl)} → {esc(new_lbl)}（{esc(updated_at)}）</div>"
    ]

    if weight_alerts:
        w_items = "".join(f"<li><strong>{esc(w.get('message'))}</strong></li>" for w in weight_alerts)
        parts.append(f"<p><strong>⚠ 馬体重 ±10kg 以上の大幅変動：</strong></p><ul>{w_items}</ul>")
    if plan_changes:
        p_items = "".join(f"<li>{esc(p.get('summary'))}</li>" for p in plan_changes)
        parts.append(f"<p><strong>買い目構成の変化：</strong></p><ul>{p_items}</ul>")
    if odds_changes:
        o_rows = "".join(
            f"<tr><td>{esc(o.get('number'))}番 {esc(o.get('horse_name'))}</td>"
            f"<td>{o.get('old_odds', 0):.1f}倍 → <strong>{o.get('new_odds', 0):.1f}倍</strong> ({o.get('odds_change_pct', 0):+.1f}%)</td>"
            f"<td>{o.get('old_ev', 0):.2f} → <strong>{o.get('new_ev', 0):.2f}</strong> ({o.get('ev_delta', 0):+.2f})</td></tr>"
            for o in odds_changes[:5]
        )
        parts.append(
            f"<div class='table-wrap'><table class='compact-table'>"
            f"<thead><tr><th>馬名</th><th>単勝オッズ変化</th><th>単勝EV変化</th></tr></thead>"
            f"<tbody>{o_rows}</tbody></table></div>"
        )
    if not (weight_alerts or plan_changes or odds_changes):
        parts.append("<p>オッズ・馬体重・買い目に大きな変動はありませんでした。</p>")

    parts.append("</div>")
    return "".join(parts)


def build_hero_html(
    meta: dict[str, Any],
    params: dict[str, Any],
    horse_metrics: list[dict[str, Any]],
    axis_strategy: dict[str, Any],
    validation: dict[str, Any],
) -> str:
    """
    公式テンプレートの .hero-card 形式で、レース概要・構造判定・予想印トップ5・妙味馬を
    すっきり一覧表示するヒーローセクション HTML を生成する。
    """
    race_name = str(meta.get("race_name", "対象レース"))
    race_date = str(meta.get("date", ""))
    course_str = f"{meta.get('course', '')} {meta.get('surface', '')}{meta.get('distance_m', '')}m"
    track_str = str(meta.get("track_condition", "未確認"))

    # 調査ゲート未通過の場合は最上部に赤アラートを表示
    gate_status = str(validation.get("gate_status", "UNVERIFIED"))
    gate_alert = ""
    if validation and gate_status != "PASS":
        gate_alert = (
            f"<div class='alert-danger'><strong>⚠ 調査不足の暫定レポート（充実度 {validation.get('completeness_pct', 0)}%）</strong>："
            f"詳細はページ下部の「07 調査エビデンス」を確認してください。</div>"
        )

    # レース構造判定（公式テンプレートの .research-question 枠を活用）
    axis_label = str(axis_strategy.get("label", "判定なし"))
    axis_sub = str(axis_strategy.get("sub_strategy", ""))
    axis_desc = str(axis_strategy.get("description", ""))
    axis_horses = axis_strategy.get("axis_horses", [])
    axis_text = " ／ ".join(
        f"{h.get('number')}番 {h.get('horse_name')}（1位比 {float(h.get('ratio_to_top', 0))*100:.0f}%）"
        for h in axis_horses
    ) or "該当なし"

    # 上位5頭の予想印（シンプルな白ベース5カード）
    max_prob = max((float(h.get("final_win_prob", 0.0)) for h in horse_metrics), default=0.01) or 0.01
    mark_cards: list[str] = []
    for idx, item in enumerate(horse_metrics[:5]):
        mark, mark_name = TOP_MARKS[idx]
        prob_pct = float(item.get("final_win_prob", 0.0)) * 100.0
        bar_w = min(100.0, (float(item.get("final_win_prob", 0.0)) / max_prob) * 100.0)
        odds = item.get("win_odds")
        odds_str = f"{odds:.1f}倍" if isinstance(odds, (int, float)) else "未確認"
        ev = item.get("win_ev")
        ev_str = f"EV {ev:.2f}" if isinstance(ev, (int, float)) else "EV -"
        ev_cls = "tag-good" if isinstance(ev, (int, float)) and ev >= 1.0 else "tag-muted"

        mark_cards.append(
            f"<div class='mark-item {'mark-top' if idx == 0 else ''}'>"
            f"<div class='mark-top-row'>"
            f"<span class='mark-sym'>{mark}</span>"
            f"<span class='mark-label'>{idx+1}位・{mark_name}</span>"
            f"{waku_badge_html(item.get('bracket'), item.get('number'))}"
            f"</div>"
            f"<div class='mark-name'>{esc(item.get('horse_name'))}</div>"
            f"<div class='mark-nums'>"
            f"<span>勝率 <strong>{prob_pct:.1f}%</strong></span>"
            f"<span>{esc(odds_str)}</span>"
            f"<span class='inline-tag {ev_cls}'>{esc(ev_str)}</span>"
            f"</div>"
            f"<div class='bar-track'><div class='bar-fill' style='width:{bar_w:.1f}%;'></div></div>"
            f"</div>"
        )

    # 単勝EV 1.0超の妙味馬
    value_horses = [h for h in horse_metrics if isinstance(h.get("win_ev"), (int, float)) and h["win_ev"] >= 1.0]
    if value_horses:
        value_line = " ／ ".join(
            f"{h.get('number')}番 {h.get('horse_name')}（{h.get('win_odds', 0):.1f}倍・EV {h['win_ev']:.2f}）"
            for h in value_horses
        )
    else:
        value_line = "該当馬なし（単勝は市場オッズと概ね一致）"

    return f"""
    <section class="hero-card" id="sec-hero">
      {gate_alert}
      <h1>{esc(race_name)} 予想レポート</h1>
      <div class="hero-meta">
        <span>開催日：{esc(race_date)}</span>
        <span>条件：{esc(course_str)}（馬場：{esc(track_str)}）</span>
        <span>指定予算：{params.get('budget_yen', 3000):,}円</span>
        <span>ブレンド：独自 {int(params.get('llm_weight_alpha', 0.35)*100)}% ／ 市場 {int(params.get('market_weight', 0.65)*100)}%</span>
      </div>
      <div class="research-question">
        <strong>レースの傾向：{esc(axis_label)}</strong>
        <div>{esc(axis_desc)}</div>
        <div class="axis-inline">軸候補の馬：{esc(axis_text)}</div>
      </div>
      <div class="mark-grid">{''.join(mark_cards)}</div>
      <div class="value-line"><strong>単勝妙味ピックアップ（EV 1.0超）：</strong>{esc(value_line)}</div>
    </section>
    """


def build_formation_guide_html(formation_guide: list[dict[str, Any]]) -> str:
    """
    購入時に迷わない「1着（軸）／2着／3着」または「軸／相手」のフォーメーション早見表 HTML を生成する。
    """
    if not formation_guide:
        return ""

    blocks: list[str] = []
    for grp in formation_guide:
        t_type = str(grp.get("ticket_type", ""))
        cnt = int(grp.get("ticket_count", 0))
        rows: list[str] = []
        for col in grp.get("columns", []):
            chips = "".join(
                f"<span class='horse-chip'>{waku_badge_html(h.get('bracket'), h.get('number'))} {esc(h.get('horse_name'))}</span>"
                for h in col.get("horses", [])
            )
            rows.append(
                f"<tr><th class='guide-th'>{esc(col.get('label'))}</th><td class='guide-td'>{chips}</td></tr>"
            )
        blocks.append(
            f"<div class='sub-block'>"
            f"<div class='sub-title'>買い方ガイド：{esc(t_type)}（採用 {cnt}点）</div>"
            f"<div class='table-wrap'><table class='guide-table'><tbody>{''.join(rows)}</tbody></table></div>"
            f"</div>"
        )
    return "".join(blocks)


def build_budget_advice_html(budget_rec: dict[str, Any]) -> str:
    """
    予算超過が発生した場合の「おすすめ予算の提案」コールアウト HTML を生成する。
    """
    if not budget_rec or not budget_rec.get("needs_more_budget"):
        return ""

    cur = int(budget_rec.get("current_budget_yen", 0))
    rec = int(budget_rec.get("recommended_budget_yen", cur))
    add = int(budget_rec.get("additional_yen", 0))
    over_cap = bool(budget_rec.get("over_cap_warning", False))
    reasons = budget_rec.get("reasons", [])
    advice = str(budget_rec.get("advice", ""))

    box_cls = "callout callout-warn" if over_cap else "callout callout-info"
    title = (
        f"予算超過（増額非推奨）：現在 {cur:,}円 → 試算 {rec:,}円（+{add:,}円）"
        if over_cap
        else f"おすすめ予算の提案：現在 {cur:,}円 → 推奨 {rec:,}円（+{add:,}円）"
    )
    reason_html = "".join(f"<li>{esc(r)}</li>" for r in reasons)

    return (
        f"<div class='{box_cls}'>"
        f"<div class='callout-title'>{esc(title)}</div>"
        f"<p>{esc(advice)}</p>"
        f"<ul>{reason_html}</ul>"
        f"</div>"
    )


def build_v3_strategy_section_html(v3_strategy: dict[str, Any], bet_plans: dict[str, Any]) -> str:
    """
    Section 01（v3.0）：全7券種＋堅実併用（計8パターン）を横断比較し、
    「モード①：徹底・的中重視（最低1.5倍以上）」と「モード②：的中×2倍回収バランス（最低2.0倍以上）」
    の2つの最適解をタブ切替で表示し、下に全8パターン比較表を並べる HTML を生成する。
    """
    if not v3_strategy or not v3_strategy.get("all_strategies"):
        return build_course_bets_section_html(bet_plans)

    recs = v3_strategy.get("recommendations", {})
    all_strats = v3_strategy.get("all_strategies", [])
    budget_yen = int(v3_strategy.get("budget_yen", 3000))

    mode_order = ["hit_rate_max", "hit_x_double"]
    tab_buttons: list[str] = []
    tab_panels: list[str] = []

    rec1_key = (recs.get("hit_rate_max", {}).get("selected_strategy") or {}).get("strategy_key")
    rec2_key = (recs.get("hit_x_double", {}).get("selected_strategy") or {}).get("strategy_key")
    same_top = (rec1_key is not None) and (rec1_key == rec2_key)
    runner_up = next((s for s in all_strats if s.get("strategy_key") != rec1_key), None)

    for idx, m_key in enumerate(mode_order):
        rec = recs.get(m_key)
        if not rec:
            continue
        active_cls = "active" if idx == 0 else ""
        label = str(rec.get("mode_label", m_key))
        tab_buttons.append(
            f"<button type='button' class='tab-btn {active_cls}' data-profile='{esc(m_key)}'>{esc(label)}</button>"
        )

        if rec.get("decision") == "SKIP" or not rec.get("selected_strategy"):
            panel_html = (
                f"<div class='callout callout-warn'>"
                f"<div class='callout-title'>{esc(label)}：見送り（ケン・0円）</div>"
                f"<p>{esc(rec.get('skip_reason', ''))}</p>"
                f"</div>"
            )
        else:
            st = rec["selected_strategy"]
            ev_val = float(st.get("portfolio_ev", 0.0))
            ev_cls = "tag-good" if ev_val >= 1.0 else "tag-warn"
            callout_cls = "callout-info" if m_key == "hit_rate_max" else "callout-mode2"
            same_note = ""
            if same_top and m_key == "hit_x_double" and runner_up:
                same_note = (
                    f"<p style='margin-top:6px;font-size:0.84rem;'>モード①と同じ買い方が1位になりました"
                    f"（当たれば {st.get('min_return_mult', 0):.2f}倍 返るため、2倍以上の条件も満たしています）。"
                    f"別の券種で買うなら、次点は <strong>{esc(runner_up.get('strategy_label'))}</strong>"
                    f"（プラスになる確率 {runner_up.get('profit_prob', 0)*100:.1f}% ／ 最低 {runner_up.get('min_return_mult', 0):.2f}倍）です。</p>"
                )
            guide_html = build_formation_guide_html(st.get("formation_guide", []))
            cards: list[str] = []
            for alloc in st.get("allocations", []):
                prob_val = alloc.get("estimated_prob")
                prob_str = f"確率 {prob_val*100:.1f}%" if isinstance(prob_val, (int, float)) else ""
                a_ev = alloc.get("estimated_ev")
                ev_str = f"EV {a_ev:.2f}" if isinstance(a_ev, (int, float)) else ""
                cards.append(
                    f"<div class='ticket-card'>"
                    f"<div class='ticket-head'>"
                    f"<span class='ticket-type'>{esc(alloc.get('ticket_type'))}</span>"
                    f"<span class='inline-tag tag-muted'>{esc(alloc.get('tier_label', '本線'))}</span>"
                    f"</div>"
                    f"<div class='ticket-main'>"
                    f"<span class='ticket-sel'>{esc(alloc.get('selection'))}</span>"
                    f"<strong class='ticket-stake'>{alloc.get('stake_yen', 0):,}円</strong>"
                    f"</div>"
                    f"<div class='ticket-meta'>"
                    f"<div>比率 {alloc.get('ratio_pct', 0):.1f}% ／ {alloc.get('odds', 0):.1f}倍 ／ {esc(prob_str)} ／ {esc(ev_str)}</div>"
                    f"<div class='ticket-payout'>払戻目安：<strong>{alloc.get('expected_payout_yen', 0):,}円</strong></div>"
                    f"</div>"
                    f"</div>"
                )

            panel_html = (
                f"<div class='callout {callout_cls}'>"
                f"<div class='callout-title'>[{esc(label)}] おすすめ買い方：{esc(st.get('strategy_label'))} "
                f"<span class='inline-tag {ev_cls}'>{esc(st.get('ev_badge', ''))}</span></div>"
                f"<p>{esc(rec.get('reason_text', ''))}</p>"
                f"{same_note}"
                f"</div>"
                f"<div class='plan-summary-bar'>"
                f"<span>予算合計 <strong>{st.get('total_allocated_yen', budget_yen):,}円</strong>（{st.get('point_count', 0)}点）</span>"
                f"<span>当たりやすさ <strong>{st.get('hit_prob', 0)*100:.1f}%</strong></span>"
                f"<span>プラスになる確率 <strong>{st.get('profit_prob', 0)*100:.1f}%</strong></span>"
                f"<span>当たったときの最低倍率 <strong>{st.get('min_return_mult', 0):.2f}倍</strong></span>"
                f"<span>期待回収率 <strong>{ev_val*100:.1f}%</strong></span>"
                f"</div>"
                f"{guide_html}"
                f"<div class='sub-block'>"
                f"<div class='sub-title'>具体的な買い目と金額配分（{len(cards)}点）</div>"
                f"<div class='ticket-grid'>{''.join(cards)}</div>"
                f"</div>"
            )

        tab_panels.append(
            f"<div class='tab-panel {active_cls}' data-profile-panel='{esc(m_key)}'>{panel_html}</div>"
        )

    # 全8パターン比較表（買い目・配分も同一テーブル内へ統合して視線移動をなくす）
    comp_rows: list[str] = []
    for st in all_strats:
        sk = st.get("strategy_key")
        badges = []
        if sk == rec1_key:
            badges.append("<span class='inline-tag tag-good'>モード①推奨</span>")
        if sk == rec2_key:
            badges.append("<span class='inline-tag tag-accent'>モード②推奨</span>")
        ev_v = float(st.get("portfolio_ev", 0.0))
        ev_tag_cls = "tag-good" if ev_v >= 1.0 else ("tag-warn" if ev_v >= 0.90 else "tag-muted")

        hit_pct = st.get("hit_prob", 0.0) * 100.0
        prof_pct = st.get("profit_prob", 0.0) * 100.0
        prob_cell = (
            f"<strong>{hit_pct:.1f}%</strong>"
            if abs(hit_pct - prof_pct) < 0.05
            else f"<strong>{hit_pct:.1f}%</strong><div class='muted-note'>プラス {prof_pct:.1f}%</div>"
        )

        allocs = st.get("allocations", [])
        chips_html = "".join(
            f"<span class='bet-mini-chip'><strong>{esc(a.get('selection'))}</strong> {a.get('stake_yen', 0):,}円</span>"
            for a in allocs
        )
        if len(allocs) <= 4:
            bets_cell = f"<div class='bet-mini-wrap'>{chips_html}</div>"
        else:
            head_chips = "".join(
                f"<span class='bet-mini-chip'><strong>{esc(a.get('selection'))}</strong> {a.get('stake_yen', 0):,}円</span>"
                for a in allocs[:3]
            )
            rest_chips = "".join(
                f"<span class='bet-mini-chip'><strong>{esc(a.get('selection'))}</strong> {a.get('stake_yen', 0):,}円</span>"
                for a in allocs[3:]
            )
            bets_cell = (
                f"<div class='bet-mini-wrap'>{head_chips}</div>"
                f"<details class='inline-details'><summary>残り {len(allocs) - 3} 点を開く</summary>"
                f"<div class='bet-mini-wrap' style='margin-top:4px;'>{rest_chips}</div></details>"
            )

        comp_rows.append(
            f"<tr class='{'row-top' if badges else ''}'>"
            f"<td><strong>{esc(st.get('strategy_label'))}</strong>"
            f"<div class='badge-sub-row'>{' '.join(badges)}</div></td>"
            f"<td>{prob_cell}</td>"
            f"<td><strong>{st.get('min_return_mult', 0):.2f}倍</strong></td>"
            f"<td><span class='inline-tag {ev_tag_cls}'>{ev_v*100:.1f}%</span></td>"
            f"<td>{bets_cell}</td>"
            f"</tr>"
        )

    return f"""
    <section class="report-section" id="sec-bets-guide">
      <div class="section-header">
        <span class="section-num">01</span>
        <h2>今回のおすすめ買い方（全券種比較・的中重視）</h2>
      </div>
      <div class="tab-bar" role="tablist">{''.join(tab_buttons)}</div>
      {''.join(tab_panels)}

      <h3>全 8 パターンの比較表（どの買い方が一番当たりやすいか）</h3>
      <p class="muted-note">予算 {budget_yen:,}円で各券種を買った場合の比較です。複数の買い目が同時に当たるケースも考慮しています。</p>
      <div class="table-wrap">
        <table class="v3-comp-table">
          <thead>
            <tr><th>買い方</th><th>当たりやすさ</th><th>最低倍率</th><th>期待回収率</th><th>具体的な買い目と配分</th></tr>
          </thead>
          <tbody>{''.join(comp_rows)}</tbody>
        </table>
      </div>
    </section>
    """


def build_course_bets_section_html(bet_plans: dict[str, Any]) -> str:
    """
    Section 01：3コース（安全・標準・高配当）のタブ切替式「買い方ガイド・おすすめ予算・採用買い目」
    HTML を生成する（多重入れ子を排したフラット設計）。
    """
    profile_order = ["conservative", "balanced", "aggressive"]
    ordered_keys = [k for k in profile_order if k in bet_plans] + [k for k in bet_plans if k not in profile_order]

    tab_buttons: list[str] = []
    tab_panels: list[str] = []
    for idx, plan_key in enumerate(ordered_keys):
        plan = bet_plans[plan_key]
        label = str(plan.get("profile_label") or plan_key)
        active_cls = "active" if (plan_key == "balanced" or (idx == 0 and "balanced" not in bet_plans)) else ""
        tab_buttons.append(
            f"<button type='button' class='tab-btn {active_cls}' data-profile='{esc(plan_key)}'>{esc(label)}</button>"
        )

        decision = plan.get("decision", "SKIP")
        syn_map = plan.get("synthetic_odds_by_type", {})
        syn_text = " ／ ".join(f"{k}:{v:.2f}倍" for k, v in syn_map.items()) if syn_map else "-"
        ev_th = plan.get("ev_threshold")
        ev_th_str = f"EV閾値 {ev_th:.2f}以上" if isinstance(ev_th, (int, float)) else ""

        if decision == "SKIP":
            body = (
                f"<div class='callout callout-warn'>"
                f"<div class='callout-title'>{esc(label)}：見送り（ケン・0円）</div>"
                f"<p>{esc(plan.get('skip_reason', ''))}</p>"
                f"</div>"
            )
        else:
            total_yen = plan.get("total_allocated_yen", 0)
            guide_html = build_formation_guide_html(plan.get("formation_guide", []))
            advice_html = build_budget_advice_html(plan.get("budget_recommendation", {}))
            cards: list[str] = []
            for alloc in plan.get("allocations", []):
                t_label = alloc.get("tier_label") or alloc.get("role", "")
                prob_val = alloc.get("estimated_prob")
                prob_str = f"確率 {prob_val*100:.1f}%" if isinstance(prob_val, (int, float)) else ""
                ev_val = alloc.get("estimated_ev")
                ev_str = f"EV {ev_val:.2f}" if isinstance(ev_val, (int, float)) else ""
                cards.append(
                    f"<div class='ticket-card'>"
                    f"<div class='ticket-head'>"
                    f"<span class='ticket-type'>{esc(alloc.get('ticket_type'))}</span>"
                    f"<span class='inline-tag tag-muted'>{esc(t_label)}</span>"
                    f"</div>"
                    f"<div class='ticket-main'>"
                    f"<span class='ticket-sel'>{esc(alloc.get('selection'))}</span>"
                    f"<strong class='ticket-stake'>{alloc.get('stake_yen', 0):,}円</strong>"
                    f"</div>"
                    f"<div class='ticket-meta'>"
                    f"<div>比率 {alloc.get('ratio_pct', 0):.1f}% ／ {alloc.get('odds', 0):.1f}倍 ／ {esc(prob_str)} ／ {esc(ev_str)}</div>"
                    f"<div class='ticket-payout'>払戻目安：<strong>{alloc.get('expected_payout_yen', 0):,}円</strong></div>"
                    f"</div>"
                    f"</div>"
                )
            body = (
                f"<div class='plan-summary-bar'>"
                f"<span>合計 <strong>{total_yen:,}円</strong></span>"
                f"<span>合成オッズ <strong>{esc(syn_text)}</strong></span>"
                f"<span>{esc(ev_th_str)}</span>"
                f"</div>"
                f"{guide_html}"
                f"{advice_html}"
                f"<div class='sub-block'>"
                f"<div class='sub-title'>採用買い目一覧（{len(cards)}点）</div>"
                f"<div class='ticket-grid'>{''.join(cards)}</div>"
                f"</div>"
            )

        tab_panels.append(
            f"<div class='tab-panel {active_cls}' data-profile-panel='{esc(plan_key)}'>{body}</div>"
        )

    return f"""
    <section class="report-section" id="sec-bets-guide">
      <div class="section-header">
        <span class="section-num">01</span>
        <h2>コース別の推奨買い目と買い方ガイド</h2>
      </div>
      <div class="tab-bar" role="tablist">{''.join(tab_buttons)}</div>
      {''.join(tab_panels)}
    </section>
    """


def _ensure_period(text: str) -> str:
    """文末に句点（。）がなければ補って日本語の文として整える。"""
    s = text.strip()
    if not s:
        return ""
    if s.endswith(("。", "！", "？", "」", "）")):
        return s
    return s + "。"


def build_thinking_narrative_html(
    full_data: dict[str, Any],
    blind_eval: dict[str, Any],
    ev_data: dict[str, Any],
) -> tuple[str, str]:
    """
    Section 02：なぜこの予想・順位・買い目になったのかを、読み物として自然な日本語で解説する
    「予想の思考プロセス」セクション HTML と、yomiyasu 検証用のプレーンテキストを返す。
    blind_evaluation.json に書き下ろし読み物（narrative_analysis）があれば優先して表示する。
    """
    meta = full_data.get("race_meta", {})
    trends = full_data.get("historical_trends", {})
    scenarios = blind_eval.get("scenarios", [])
    horse_metrics = ev_data.get("horse_metrics", [])
    axis_strategy = ev_data.get("axis_strategy", {})
    compact = ev_data.get("compact_strategy", {})
    bet_plans = ev_data.get("bet_plans", {})
    custom_narrative = blind_eval.get("narrative_analysis") or {}

    race_name = str(meta.get("race_name", "対象レース"))
    course_desc = f"{meta.get('course', '')}{meta.get('surface', '')}{meta.get('distance_m', '')}m"

    # シナリオIDを自然な日本語ラベルへ変換する辞書（scenario_A -> シナリオA など）
    sc_label_map: dict[str, str] = {}
    for idx, sc in enumerate(scenarios):
        s_id = str(sc.get("id", f"scenario_{idx+1}"))
        sc_label_map[s_id] = f"シナリオ{chr(65 + idx)}" if idx < 26 else f"シナリオ{idx + 1}"

    # 第1章：レース像と展開の分かれ目
    if custom_narrative.get("race_overview"):
        step1_paragraphs = [str(p).strip() for p in custom_narrative["race_overview"] if str(p).strip()]
    else:
        step1_paragraphs = [
            f"今回の{race_name}（{course_desc}）では、単勝オッズや人気順をいっさい見ない状態で、全出走馬の近走内容・血統・枠順・展開をフラットに評価しました。"
        ]
        trend_bits = [
            _ensure_period(str(trends.get(k, "")))
            for k in ("bracket_rule", "running_style_rule", "bloodline_rule")
            if str(trends.get(k, "")).strip()
        ]
        if trend_bits:
            step1_paragraphs.append("過去傾向の要点は次のとおりです。" + " ".join(trend_bits))
        for idx, sc in enumerate(scenarios):
            s_name = str(sc.get("name", sc.get("id", "")))
            s_prob = int(round(float(sc.get("probability", 0.5)) * 100))
            lead = "本線として想定した展開が" if idx == 0 else "一方で、対抗シナリオとして想定した展開が"
            s_pace = _ensure_period(str(sc.get("pace_summary", "")))
            step1_paragraphs.append(f"{lead}「{s_name}」（生起確率 {s_prob}%）です。{s_pace}".strip())

    # 第2章：上位印（◎○▲☆△）を選んだ理由
    if custom_narrative.get("top_horses"):
        step2_items = [
            (str(item.get("heading", "")).strip(), str(item.get("body", "")).strip())
            for item in custom_narrative["top_horses"]
            if item.get("heading") and item.get("body")
        ]
    else:
        notes_by_num: dict[int, dict[str, str]] = {}
        for sc in scenarios:
            s_id = str(sc.get("id", ""))
            for ev_item in sc.get("horse_evaluations", []):
                num = int(ev_item["number"])
                note = str(ev_item.get("note", "")).strip()
                if note:
                    notes_by_num.setdefault(num, {})[s_id] = note
        step2_items = []
        for idx, h in enumerate(horse_metrics[:5]):
            mark, mark_name = TOP_MARKS[idx]
            num = int(h["number"])
            name = str(h["horse_name"])
            llm_pct = float(h.get("llm_win_prob", 0.0)) * 100.0
            fin_pct = float(h.get("final_win_prob", 0.0)) * 100.0
            s_scores = h.get("scenario_scores", {})
            score_summary = " ／ ".join(
                f"{sc_label_map.get(k, k)} {v:.0f}点" for k, v in s_scores.items() if isinstance(v, (int, float))
            )
            horse_notes = notes_by_num.get(num, {})
            first_note = _ensure_period(next(iter(horse_notes.values()), "総合的な地力と展開適性を高く評価しました。"))
            heading = f"{mark} {mark_name}：{num}番 {name}（独自勝率 {llm_pct:.1f}% → ブレンド勝率 {fin_pct:.1f}%）"
            body = f"採点結果は {score_summary} です。評価メモ：{first_note}"
            step2_items.append((heading, body))

    # 第3章：オッズ開示で見えた市場とのズレ
    if custom_narrative.get("market_gap"):
        step3_paragraphs = [str(p).strip() for p in custom_narrative["market_gap"] if str(p).strip()]
    else:
        value_horses = [h for h in horse_metrics if isinstance(h.get("win_ev"), (int, float)) and h["win_ev"] >= 1.0]
        overbet_horses = [
            h for h in horse_metrics[:6]
            if isinstance(h.get("win_ev"), (int, float)) and h["win_ev"] < 0.85
        ]
        step3_paragraphs = []
        if value_horses:
            v_text = "、".join(
                f"{h['number']}番 {h['horse_name']}（単勝 {h['win_odds']:.1f}倍・EV {h['win_ev']:.2f}）"
                for h in value_horses[:4]
            )
            step3_paragraphs.append(
                f"オッズを開示して独自勝率（35%）と市場勝率（65%）を統合した結果、市場から過小評価されている妙味馬として {v_text} が浮かび上がりました。"
            )
        else:
            step3_paragraphs.append(
                "オッズを開示して独自勝率と市場勝率を照合したところ、単勝ベースで EV 1.0 を超える明確な割安馬は見当たりませんでした。"
            )
        if overbet_horses:
            o_text = "、".join(
                f"{h['number']}番 {h['horse_name']}（EV {h['win_ev']:.2f}）"
                for h in overbet_horses[:3]
            )
            step3_paragraphs.append(
                f"反対に、人気が先行して期待値が下がっている馬は {o_text} です。地力は認めつつも、馬券上は過剰投資を避けて相手・押さえ止まりとしました。"
            )

    # 第4章：混戦度の判定と最終的な買い方の結論
    if custom_narrative.get("final_decision"):
        step4_paragraphs = [str(p).strip() for p in custom_narrative["final_decision"] if str(p).strip()]
    else:
        axis_label = str(axis_strategy.get("label", ""))
        axis_desc = _ensure_period(str(axis_strategy.get("description", "")))
        cons_plan = bet_plans.get("conservative", {})
        cons_note = (
            "安全コースでは的中率とEVの両立条件を満たす堅実な買い目がなかったため、無理に大穴へ逃げず「見送り（ケン）」としています。"
            if cons_plan.get("decision") == "SKIP"
            else f"安全コースは合計 {cons_plan.get('total_allocated_yen', 0):,}円 で堅実な馬券を選定しています。"
        )
        compact_verdict = _ensure_period(str(compact.get("verdict", ""))) if compact.get("applicable") else ""
        step4_paragraphs = [
            f"1位勝率の70%ラインでレース構造を判定したところ、このレースは「{axis_label}」となりました。{axis_desc}",
            f"{cons_note} 混戦時の削ぎ落とし案としては、{compact_verdict}".strip() if compact_verdict else cons_note,
        ]

    step1_html = "".join(f"<p>{esc(p)}</p>" for p in step1_paragraphs)
    step2_html = "".join(
        f"<div class='prose-horse'><h4>{esc(hd)}</h4><p>{esc(bd)}</p></div>"
        for hd, bd in step2_items
    )
    step3_html = "".join(f"<p>{esc(p)}</p>" for p in step3_paragraphs)
    step4_html = "".join(f"<p>{esc(p)}</p>" for p in step4_paragraphs)

    section_html = f"""
    <section class="report-section" id="sec-story">
      <div class="section-header">
        <span class="section-num">02</span>
        <h2>予想の思考プロセス（なぜこの予想になったのか）</h2>
      </div>
      <h3>1. オッズを隠して見たレースの全体像と展開の分かれ目</h3>
      {step1_html}
      <h3>2. 上位印（◎○▲☆△）をこの順番に選んだ理由</h3>
      {step2_html}
      <h3>3. オッズを開示して見えた「市場とのズレ」</h3>
      {step3_html}
      <h3>4. 混戦度の判定と最終的な買い方の結論</h3>
      {step4_html}
    </section>
    """

    plain_parts = (
        ["## 予想の思考プロセス"]
        + step1_paragraphs
        + [f"### {hd}\n{bd}" for hd, bd in step2_items]
        + step3_paragraphs
        + step4_paragraphs
    )
    return section_html, "\n\n".join(plain_parts)


def build_mixed_strategies_html(
    compact_strategy: dict[str, Any],
    scenario_plans: dict[str, Any],
    bet_plans: dict[str, Any],
) -> str:
    """
    Section 03：混戦レースでの現実的な3つの戦略（見送り／単勝・馬連への削ぎ落とし／
    シナリオ決め打ち切替）をスッキリ整理したセクション HTML を生成する。
    """
    cons = bet_plans.get("conservative", {})
    if cons.get("decision") == "SKIP":
        s1_html = f"<p><strong>判定：安全コースは自動「見送り（0円）」です。</strong> {esc(cons.get('skip_reason', ''))}</p>"
    else:
        s1_html = (
            f"<p>安全コースは堅実条件を満たす買い目があります（合計 {cons.get('total_allocated_yen', 0):,}円）。"
            f"直前オッズで EV 1.05 を下回る場合は見送りへ切り替えてください。</p>"
        )

    if compact_strategy.get("applicable"):
        win_rows = "".join(
            f"<tr><td>{waku_badge_html(w.get('bracket'), w.get('number'))} <strong>{esc(w.get('horse_name'))}</strong></td>"
            f"<td>{w.get('win_odds', 0):.1f}倍</td><td>{w.get('final_win_prob', 0)*100:.1f}%</td>"
            f"<td><strong>{w.get('win_ev', 0):.2f}</strong></td></tr>"
            for w in compact_strategy.get("win_picks", [])
        )
        box_rows = "".join(
            f"<tr><td><strong>{esc(b.get('selection'))}</strong>（{esc(b.get('label'))}）</td>"
            f"<td>{b.get('odds', 0):.1f}倍</td><td>{b.get('estimated_prob', 0)*100:.1f}%</td>"
            f"<td><strong>{b.get('estimated_ev', 0):.2f}</strong></td></tr>"
            for b in compact_strategy.get("umaren_box", [])
        )
        syn_box = compact_strategy.get("umaren_box_synthetic_odds", 0.0)
        prob_box = compact_strategy.get("umaren_box_total_prob", 0.0) * 100.0
        s2_html = (
            f"<p><strong>結論：</strong>{esc(compact_strategy.get('verdict', ''))}</p>"
            f"<div class='two-col-tables'>"
            f"<div><div class='sub-title'>単勝 1〜2点候補（控除率20%）</div>"
            f"<div class='table-wrap'><table class='compact-table'><thead><tr><th>対象馬</th><th>オッズ</th><th>勝率</th><th>EV</th></tr></thead><tbody>{win_rows}</tbody></table></div></div>"
            f"<div><div class='sub-title'>上位軸 馬連BOX（合成 {syn_box:.2f}倍・合計的中率 {prob_box:.1f}%）</div>"
            f"<div class='table-wrap'><table class='compact-table'><thead><tr><th>組み合わせ</th><th>参考オッズ</th><th>確率</th><th>EV</th></tr></thead><tbody>{box_rows}</tbody></table></div></div>"
            f"</div>"
        )
    else:
        s2_html = "<p>一強型（1頭軸）のため、混戦向けの券種削ぎ落としは不要です。</p>"

    sc_tabs: list[str] = []
    sc_panels: list[str] = []
    for idx, (s_id, sp) in enumerate(scenario_plans.items()):
        active = "active" if idx == 0 else ""
        s_name = str(sp.get("name", s_id))
        s_prob = int(round(float(sp.get("probability", 0.5)) * 100))
        sc_tabs.append(
            f"<button type='button' class='tab-btn {active}' data-sc-tab='{esc(s_id)}'>"
            f"{esc(s_id)} 決め打ち（想定 {s_prob}%）</button>"
        )
        s_axis = sp.get("axis_strategy", {})
        s_top = sp.get("top_horses", [])[:3]
        top_text = " ／ ".join(
            f"{h.get('number')}番 {h.get('horse_name')}（勝率 {h.get('final_win_prob', 0)*100:.1f}%・EV {h.get('win_ev', 0):.2f}）"
            for h in s_top
        )
        s_bal = sp.get("bet_plans", {}).get("balanced", {})
        s_cons = sp.get("bet_plans", {}).get("conservative", {})
        s_guide = build_formation_guide_html(s_bal.get("formation_guide", []))
        s_cons_text = "見送り（0円）" if s_cons.get("decision") == "SKIP" else f"{s_cons.get('total_allocated_yen', 0):,}円"
        s_bal_text = "見送り（0円）" if s_bal.get("decision") == "SKIP" else f"{s_bal.get('total_allocated_yen', 0):,}円（{len(s_bal.get('allocations', []))}点）"

        sc_panels.append(
            f"<div class='sc-panel {active}' data-sc-panel='{esc(s_id)}'>"
            f"<p><strong>{esc(s_name)}</strong></p>"
            f"<p class='muted-note'>前提条件：{esc(sp.get('condition', ''))}</p>"
            f"<div class='plan-summary-bar'>"
            f"<span>軸判定：<strong>{esc(s_axis.get('label', ''))}</strong></span>"
            f"<span>安全コース：<strong>{esc(s_cons_text)}</strong></span>"
            f"<span>標準コース：<strong>{esc(s_bal_text)}</strong></span>"
            f"</div>"
            f"<p><strong>このシナリオの上位3頭：</strong>{esc(top_text)}</p>"
            f"{s_guide}"
            f"</div>"
        )

    return f"""
    <section class="report-section" id="sec-strategies">
      <div class="section-header">
        <span class="section-num">03</span>
        <h2>混戦レースでの現実的な 3 つの戦略（当日判断ガイド）</h2>
      </div>
      <h3>戦略 ①：見送り（ケン）を最良の選択肢にする</h3>
      {s1_html}
      <h3>戦略 ②：券種を下げて単勝・馬連へ削ぎ落とす</h3>
      {s2_html}
      <h3>戦略 ③：どれか 1 つのシナリオに割り切る（決め打ちプラン）</h3>
      <p class="muted-note">発走前の馬場・トラックバイアスを見て、成立しそうなシナリオを1つだけ選び、外れたら潔く捨てる戦略です。</p>
      <div class="tab-bar" role="tablist">{''.join(sc_tabs)}</div>
      {''.join(sc_panels)}
    </section>
    """


def build_bet_plan_sections(bet_plans: dict[str, Any]) -> str:
    """Section 04：3コース分の買い目・資金配分詳細テーブル（7列準拠）HTML を組み立てる。"""
    blocks: list[str] = []
    profile_order = ["conservative", "balanced", "aggressive"]
    ordered_keys = [k for k in profile_order if k in bet_plans] + [k for k in bet_plans if k not in profile_order]

    for plan_name in ordered_keys:
        plan = bet_plans[plan_name]
        label = str(plan.get("profile_label") or plan_name)
        decision = plan.get("decision", "SKIP")
        syn_map = plan.get("synthetic_odds_by_type", {})
        syn_text = " ／ ".join(f"{k}:{v:.2f}倍" for k, v in syn_map.items()) if syn_map else "-"
        total_yen = plan.get("total_allocated_yen", 0)
        ev_th = plan.get("ev_threshold")
        ev_th_str = f"EV閾値 {ev_th:.2f}以上" if isinstance(ev_th, (int, float)) else ""

        if decision == "SKIP":
            blocks.append(
                f"<h3>{esc(label)}（見送り：0円 ／ {esc(ev_th_str)}）</h3>"
                f"<p class='muted-note'>{esc(plan.get('skip_reason', '条件を満たさないため見送り'))}</p>"
            )
            continue

        torigami_note = "あり（要確認）" if plan.get("has_main_torigami") else "なし"
        rows: list[str] = []
        for alloc in plan.get("allocations", []):
            ratio = float(alloc.get("ratio_pct", 0.0))
            prob_val = alloc.get("estimated_prob")
            prob_str = f"{prob_val * 100:.2f}%" if isinstance(prob_val, (int, float)) else "-"
            ev_val = alloc.get("estimated_ev")
            ev_str = f"{ev_val:.2f}" if isinstance(ev_val, (int, float)) else "-"
            tier_label = alloc.get("tier_label") or alloc.get("role", "")
            rows.append(
                f"<tr>"
                f"<td><span class='inline-tag tag-accent'>{esc(alloc.get('ticket_type'))}</span> <strong>{esc(alloc.get('selection'))}</strong></td>"
                f"<td>{esc(prob_str)}</td>"
                f"<td>{alloc.get('odds', 0.0):.1f}倍</td>"
                f"<td><strong>{esc(ev_str)}</strong></td>"
                f"<td><span class='inline-tag tag-muted'>{esc(tier_label)}</span></td>"
                f"<td><strong>{alloc.get('stake_yen', 0):,}円</strong> <span class='muted-note'>({ratio:.1f}%)</span></td>"
                f"<td><strong>{alloc.get('expected_payout_yen', 0):,}円</strong></td>"
                f"</tr>"
            )

        blocks.append(
            f"<h3>{esc(label)}（合計：{total_yen:,}円 ／ 合成オッズ：{esc(syn_text)} ／ 本線トリガミ：{torigami_note}）</h3>"
            f"<div class='table-wrap'><table>"
            f"<thead><tr><th>買い目</th><th>推定確率</th><th>オッズ</th><th>EV</th><th>位置づけ</th><th>配分金額</th><th>想定払戻（最低）</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody>"
            f"</table></div>"
        )
    return "\n".join(blocks)


def build_horse_metrics_rows(horse_metrics: list[dict[str, Any]], scenario_ids: list[str]) -> str:
    """Section 05：各馬の印・枠色・シナリオ別スコア・独自勝率・市場勝率・ブレンド勝率・EV の表行 HTML を組み立てる。"""
    rows: list[str] = []
    for idx, item in enumerate(horse_metrics, start=1):
        mark_str = TOP_MARKS[idx - 1][0] if idx <= len(TOP_MARKS) else ""
        ev = item.get("win_ev")
        ev_str = f"{ev:.2f}" if isinstance(ev, (int, float)) else "未確認"
        odds = item.get("win_odds")
        odds_str = f"{odds:.1f}倍" if isinstance(odds, (int, float)) else "未確認"
        label = str(item.get("ev_label", ""))
        tag_cls = "tag-good" if "妙味" in label else ("tag-warn" if "過剰" in label else "tag-muted")
        row_cls = "row-top" if idx <= 3 else ("row-value" if isinstance(ev, (int, float)) and ev >= 1.0 else "")

        score_cells = "".join(
            f"<td>{esc(item.get('scenario_scores', {}).get(s_id, '-'))}</td>"
            for s_id in scenario_ids
        )
        rows.append(
            f"<tr class='{row_cls}'>"
            f"<td><strong>{idx}</strong> {esc(mark_str)}</td>"
            f"<td>{waku_badge_html(item.get('bracket'))}</td>"
            f"<td><strong>{esc(item.get('number'))}</strong></td>"
            f"<td><strong>{esc(item.get('horse_name'))}</strong></td>"
            f"<td>{esc(odds_str)}</td>"
            f"{score_cells}"
            f"<td>{item.get('llm_win_prob', 0.0) * 100:.1f}%</td>"
            f"<td>{item.get('market_win_prob', 0.0) * 100:.1f}%</td>"
            f"<td><strong>{item.get('final_win_prob', 0.0) * 100:.1f}%</strong></td>"
            f"<td><strong>{esc(ev_str)}</strong></td>"
            f"<td><span class='inline-tag {tag_cls}'>{esc(label)}</span></td>"
            f"</tr>"
        )
    return "\n".join(rows)


def build_audit_panel_html(validation: dict[str, Any], yomiyasu_result: dict[str, Any]) -> str:
    """
    Section 07：調査エビデンス（自動監査パネル）HTML を公式テンプレートの落ち着いたスタイルで生成する。
    """
    gate_status = str(validation.get("gate_status", "UNVERIFIED"))
    completeness = validation.get("completeness_pct", 0.0)
    checked_at = validation.get("checked_at", "未記録")
    method = validation.get("acquisition_method", "未記録")
    gaps = validation.get("research_gaps", [])
    source_urls = validation.get("source_urls", [])
    blind_audit = validation.get("blind_audit", {})
    trend_checks = validation.get("trend_checks", {})
    per_horse = validation.get("per_horse_audit", [])

    warning_banner = ""
    if gate_status != "PASS":
        gap_list = "".join(f"<li>{esc(g)}</li>" for g in gaps) if gaps else "<li>品質ゲート未通過</li>"
        warning_banner = (
            f"<div class='alert-danger'>"
            f"<strong>⚠ 調査不足の状態で暫定生成されました（判定：{esc(gate_status)} ／ 充実度：{completeness}%）</strong>"
            f"<ul>{gap_list}</ul>"
            f"</div>"
        )

    gate_cls = "tag-good" if gate_status == "PASS" else "tag-danger"
    gate_label = "PASS（全必須項目を確認済）" if gate_status == "PASS" else "要追加調査（暫定実行）"
    yomi_cls = "tag-good" if yomiyasu_result.get("executed") and yomiyasu_result.get("error", 0) == 0 else "tag-warn"
    yomi_text = yomiyasu_result.get("summary", "未実行")

    trend_chips = " ".join(
        f"<span class='inline-tag {'tag-good' if trend_checks.get(k) else 'tag-danger'}'>"
        f"{'✓' if trend_checks.get(k) else '✕'} {esc(lbl)}</span>"
        for k, lbl in TREND_LABELS.items()
    )
    url_items = (
        "".join(f"<li><a href='{esc(u)}' target='_blank' rel='noopener noreferrer'>{esc(u)}</a></li>" for u in source_urls)
        if source_urls
        else "<li>出典URL未記録</li>"
    )

    horse_rows = []
    for h in per_horse:
        horse_rows.append(
            f"<tr>"
            f"<td>{esc(h.get('number'))}</td>"
            f"<td><strong>{esc(h.get('horse_name'))}</strong></td>"
            f"<td><span class='inline-tag {'tag-good' if h.get('history_ok') else 'tag-danger'}'>{esc(h.get('recent_race_count', 0))}走</span></td>"
            f"<td><span class='inline-tag {'tag-good' if h.get('pedigree_ok') else 'tag-danger'}'>{esc(h.get('pedigree_text', '未取得'))}</span></td>"
            f"<td><span class='inline-tag {'tag-good' if h.get('training_ok') else 'tag-warn'}'>{'取得済' if h.get('training_ok') else '未確認'}</span></td>"
            f"<td><span class='inline-tag {'tag-good' if h.get('body_weight_ok') else 'tag-warn'}'>{esc(h.get('body_weight_text', '未確認'))}</span></td>"
            f"<td><span class='inline-tag {'tag-good' if h.get('all_required_ok') else 'tag-danger'}'>{'OK' if h.get('all_required_ok') else '不足'}</span></td>"
            f"</tr>"
        )
    horse_table_html = "".join(horse_rows) if horse_rows else "<tr><td colspan='7'>監査データなし</td></tr>"

    stripped_cnt = blind_audit.get("stripped_field_count", 0)
    blind_sha = blind_audit.get("blind_file_sha256", "未記録")

    return f"""
    <section class="report-section" id="sec-audit">
      <div class="section-header">
        <span class="section-num">07</span>
        <h2>調査エビデンス（自動監査パネル）</h2>
      </div>
      {warning_banner}
      <div class="table-wrap">
        <table class="audit-kv-table">
          <tbody>
            <tr><th>品質ゲート判定</th><td><span class="inline-tag {gate_cls}">{esc(gate_label)}</span>（調査充実度：<strong>{completeness}%</strong>）</td></tr>
            <tr><th>オッズ非参照の確認</th><td>評価用データからオッズ関連の {stripped_cnt} 項目を除去済 ／ SHA256: <code>{esc(blind_sha)}</code></td></tr>
            <tr><th>日本語推敲（yomiyasu）</th><td><span class="inline-tag {yomi_cls}">{esc(yomi_text)}</span></td></tr>
            <tr><th>取得手段・検査日時</th><td>{esc(method)} ／ {esc(checked_at)}</td></tr>
            <tr><th>過去傾向 7 項目</th><td><div class="chip-wrap">{trend_chips}</div></td></tr>
          </tbody>
        </table>
      </div>
      <h3>参照した一次出典 URL</h3>
      <ul class="source-list">{url_items}</ul>
      <details style="margin-top: 16px;" {'open' if gate_status != 'PASS' else ''}>
        <summary style="cursor: pointer; font-weight: 600;">全頭ごとの調査完了チェック表を開く（クリックで開閉）</summary>
        <div class="table-wrap" style="margin-top: 10px;">
          <table>
            <thead>
              <tr><th>馬番</th><th>馬名</th><th>過去走数（3走以上必須）</th><th>血統（父×母父）</th><th>調教メモ</th><th>馬体重</th><th>必須判定</th></tr>
            </thead>
            <tbody>{horse_table_html}</tbody>
          </table>
        </div>
      </details>
    </section>
    """


def render_html_report(
    race_dir: Path,
    output_dir: Path,
    publish_portal: bool = False,
) -> Path:
    """
    html-publisher 公式テンプレート（research-report.html）準拠の
    2カラム自己完結型 HTML 予想レポートを生成して保存する。
    """
    full_data = load_json(race_dir / "race_input_full.json")
    blind_eval = load_json(race_dir / "blind_evaluation.json")
    ev_data = load_json(race_dir / "ev_and_allocation.json")

    validation_path = race_dir / "validation_summary.json"
    validation = load_json(validation_path) if validation_path.exists() else {}
    diff_path = race_dir / "phase_diff.json"
    phase_diff = load_json(diff_path) if diff_path.exists() else {}

    meta = full_data.get("race_meta", {})
    params = ev_data.get("parameters", {})
    scenarios = blind_eval.get("scenarios", [])
    scenario_ids = [str(s["id"]) for s in scenarios]
    horse_metrics = ev_data.get("horse_metrics", [])
    bet_plans = ev_data.get("bet_plans", {})
    axis_strategy = ev_data.get("axis_strategy", {})
    compact_strategy = ev_data.get("compact_strategy", {})
    scenario_plans = ev_data.get("scenario_plans", {})
    v3_strategy = ev_data.get("v3_strategy", {})

    hero_html = build_hero_html(meta, params, horse_metrics, axis_strategy, validation)
    phase_diff_html = build_phase_diff_html(phase_diff)
    course_bets_html = build_v3_strategy_section_html(v3_strategy, bet_plans)
    story_html, story_plain = build_thinking_narrative_html(full_data, blind_eval, ev_data)
    mixed_strategies_html = build_mixed_strategies_html(compact_strategy, scenario_plans, bet_plans)
    bet_detail_html = build_bet_plan_sections(bet_plans)
    scenario_headers = "".join(f"<th>スコア({esc(s_id)})</th>" for s_id in scenario_ids)
    metrics_rows = build_horse_metrics_rows(horse_metrics, scenario_ids)

    missing_items = validation.get("missing_fields", []) or full_data.get("data_quality", {}).get("missing_fields", [])
    missing_html = "".join(f"<li><code>{esc(m)}</code></li>" for m in missing_items) if missing_items else "<li>特記事項なし</li>"
    pre_race_checks = blind_eval.get(
        "pre_race_checks",
        [
            "発走 60 分前の公式馬体重（±10kg 以上の大幅増減がないか）",
            "当日の公式馬場状態と直前レースの勝ち時計・内外バイアス",
            "発走 15 分前の確定オッズでトリガミや合成オッズ下限割れが起きていないか",
        ],
    )
    checks_html = "".join(f"<li>{esc(c)}</li>" for c in pre_race_checks)
    failure_patterns = blind_eval.get(
        "failure_patterns",
        ["想定ペースが完全に外れ、内枠勢が包まれるか極端なスロー前残りになった場合。"],
    )
    failure_html = "".join(f"<li>{esc(fp)}</li>" for fp in failure_patterns)

    # レポート全体の文章（おすすめ理由・比較説明・思考プロセス・シナリオ・確認項目）を yomiyasu_lint.py で一括チェック
    prose_parts = [
        f"# {meta.get('race_name', '対象レース')} 予想レポート",
        str(axis_strategy.get("description", "")),
        story_plain,
    ]
    for rec_item in v3_strategy.get("recommendations", {}).values():
        if rec_item.get("reason_text"):
            prose_parts.append(str(rec_item["reason_text"]))
        if rec_item.get("skip_reason"):
            prose_parts.append(str(rec_item["skip_reason"]))
    for st_item in v3_strategy.get("all_strategies", []):
        if st_item.get("note"):
            prose_parts.append(str(st_item["note"]))
    for s in scenarios:
        prose_parts.append(f"## {s.get('name', '')}")
        prose_parts.append(str(s.get("condition", "")))
        prose_parts.append(str(s.get("pace_summary", "")))
    for c in pre_race_checks:
        prose_parts.append(f"- {c}")
    for fp in failure_patterns:
        prose_parts.append(f"- {fp}")
    yomiyasu_result = run_yomiyasu_lint("\n\n".join(p for p in prose_parts if p.strip()) + "\n")
    if yomiyasu_result.get("executed") and (yomiyasu_result.get("error", 0) > 0 or yomiyasu_result.get("warn", 0) > 0):
        print(
            f"WARN: yomiyasu で指摘が検出されました -> {yomiyasu_result['summary']}。"
            f"文章を見直して error 0 / warn 0 にしてください。",
            file=sys.stderr,
        )
    audit_panel_html = build_audit_panel_html(validation, yomiyasu_result)

    race_name = str(meta.get("race_name", "対象レース"))
    race_id = str(meta.get("race_id", race_dir.name))
    race_date = str(meta.get("date", datetime.now().strftime("%Y-%m-%d")))
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M")

    portal_link_html = (
        '<a class="back-link" href="../index.html">← 一覧ポータルへ戻る</a>'
        if publish_portal
        else '<span class="back-link">汎用AI競馬予想レポート</span>'
    )

    html_content = f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{esc(race_name)} 予想レポート</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+JP:wght@400;500;600;700&family=IBM+Plex+Sans:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
  <style>
    /* html-publisher 公式テンプレート（research-report.html / スイス・テクニカルマニュアル方針）準拠 */
    :root {{
      --bg-canvas: #F8FAFC;
      --bg-surface: #FFFFFF;
      --bg-subtle: #F1F5F9;
      --ink-primary: #0F172A;
      --ink-secondary: #334155;
      --ink-muted: #475569;
      --border-hairline: #E2E8F0;
      --border-strong: #CBD5E1;
      --accent: #1D4ED8;
      --accent-hover: #1E40AF;
      --accent-soft: #EFF6FF;
      --accent-border: #BFDBFE;
      --deep-bg: #ECFDF5;
      --deep-ink: #047857;
      --deep-border: #A7F3D0;
      --warn-bg: #FFFBEB;
      --warn-ink: #92400E;
      --warn-border: #FDE68A;
      --risk-bg: #FEF2F2;
      --risk-ink: #B91C1C;
      --risk-border: #FECACA;
      --font-sans: "IBM Plex Sans JP", "IBM Plex Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      --radius-sm: 4px;
      --radius-md: 8px;
      --radius-lg: 12px;
    }}
    *, *::before, *::after {{ box-sizing: border-box; }}
    html {{ scroll-behavior: smooth; }}
    body {{
      margin: 0; min-height: 100dvh; font-family: var(--font-sans); font-size: 15.5px;
      line-height: 1.8; color: var(--ink-primary); background-color: var(--bg-canvas);
      -webkit-font-smoothing: antialiased;
    }}
    a {{ color: var(--accent); text-decoration: underline; text-underline-offset: 3px; }}
    a:hover {{ color: var(--accent-hover); }}
    code {{ font-family: var(--font-mono); font-size: 0.85em; background: var(--bg-subtle); padding: 1px 6px; border-radius: var(--radius-sm); border: 1px solid var(--border-hairline); }}

    /* 上部バー */
    .top-bar {{ background: var(--bg-surface); border-bottom: 1px solid var(--border-hairline); position: sticky; top: 0; z-index: 20; }}
    .top-bar-inner {{ max-width: 1180px; margin: 0 auto; padding: 12px 20px; display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }}
    .back-link {{ font-size: 0.9rem; font-weight: 600; text-decoration: none; color: var(--accent); }}
    .back-link:hover {{ text-decoration: underline; }}
    .meta-badges {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 0.8rem; }}
    .badge {{ display: inline-block; padding: 2px 10px; border-radius: 999px; font-weight: 600; border: 1px solid var(--border-hairline); background: var(--bg-subtle); color: var(--ink-secondary); white-space: nowrap; }}
    .badge-deep {{ background: var(--deep-bg); color: var(--deep-ink); border-color: var(--deep-border); }}

    /* 2カラム・レイアウト */
    .page-shell {{ max-width: 1180px; margin: 0 auto; padding: 28px 20px 64px; display: grid; grid-template-columns: 232px minmax(0, 1fr); gap: 28px; align-items: start; }}
    .toc-panel {{ position: sticky; top: 70px; background: var(--bg-surface); border: 1px solid var(--border-hairline); border-radius: var(--radius-lg); padding: 16px; }}
    .toc-title {{ margin: 0 0 10px; font-size: 0.78rem; font-weight: 700; letter-spacing: 0.06em; color: var(--ink-muted); }}
    .toc-list {{ list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 5px; }}
    .toc-link {{ display: flex; gap: 8px; font-size: 0.86rem; line-height: 1.45; color: var(--ink-secondary); text-decoration: none; padding: 5px 7px; border-radius: var(--radius-sm); }}
    .toc-link:hover {{ background: var(--bg-subtle); color: var(--accent); }}
    .toc-num {{ font-family: var(--font-mono); font-size: 0.76rem; color: var(--ink-muted); flex-shrink: 0; }}

    /* メインカラム */
    .report-main {{ display: flex; flex-direction: column; gap: 24px; min-width: 0; }}
    .hero-card, .report-section {{ background: var(--bg-surface); border: 1px solid var(--border-hairline); border-radius: var(--radius-lg); padding: 28px 32px; }}
    .hero-card h1 {{ margin: 0 0 10px; font-size: clamp(1.4rem, 2.3vw, 1.8rem); line-height: 1.35; }}
    .hero-meta {{ display: flex; flex-wrap: wrap; gap: 8px 16px; font-size: 0.85rem; color: var(--ink-muted); margin-bottom: 16px; }}
    .research-question {{ background: var(--bg-subtle); border-left: 4px solid var(--deep-ink); padding: 14px 18px; border-radius: 0 var(--radius-md) var(--radius-md) 0; margin: 0 0 20px; font-size: 0.92rem; }}
    .research-question strong {{ display: block; color: var(--deep-ink); margin-bottom: 4px; font-size: 0.9rem; }}
    .axis-inline {{ margin-top: 6px; font-size: 0.86rem; color: var(--ink-primary); font-weight: 600; }}

    /* セクション見出し */
    .section-header {{ display: flex; align-items: baseline; gap: 10px; margin-bottom: 18px; padding-bottom: 10px; border-bottom: 1px solid var(--border-hairline); }}
    .section-num {{ font-family: var(--font-mono); font-size: 0.84rem; font-weight: 600; color: var(--deep-ink); background: var(--deep-bg); padding: 2px 8px; border-radius: var(--radius-sm); }}
    .report-section h2 {{ margin: 0; font-size: 1.2rem; line-height: 1.35; }}
    .report-section h3 {{ margin: 22px 0 8px; font-size: 1rem; color: var(--ink-primary); border-left: 3px solid var(--accent); padding-left: 10px; }}
    .report-section h3:first-of-type {{ margin-top: 6px; }}
    .report-section p {{ margin: 0 0 12px; color: var(--ink-secondary); }}
    .report-section ul {{ margin: 0 0 14px; padding-left: 1.4em; color: var(--ink-secondary); }}
    .muted-note {{ font-size: 0.85rem; color: var(--ink-muted); }}

    /* 枠色・インラインタグ */
    .waku-badge {{ display: inline-block; padding: 1px 7px; border-radius: 4px; border: 1px solid; font-size: 0.76rem; font-weight: 700; line-height: 1.4; white-space: nowrap; }}
    .inline-tag {{ display: inline-block; padding: 1px 7px; border-radius: 4px; font-size: 0.76rem; font-weight: 600; white-space: nowrap; }}
    .tag-accent {{ background: var(--accent-soft); color: var(--accent); }}
    .tag-good {{ background: var(--deep-bg); color: var(--deep-ink); }}
    .tag-warn {{ background: var(--warn-bg); color: var(--warn-ink); }}
    .tag-danger {{ background: var(--risk-bg); color: var(--risk-ink); }}
    .tag-muted {{ background: var(--bg-subtle); color: var(--ink-muted); }}

    /* 予想印トップ5 */
    .mark-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(155px, 1fr)); gap: 10px; margin-bottom: 14px; }}
    .mark-item {{ border: 1px solid var(--border-hairline); border-radius: var(--radius-md); padding: 12px; background: var(--bg-surface); }}
    .mark-top {{ border-color: var(--accent); background: var(--accent-soft); }}
    .mark-top-row {{ display: flex; align-items: center; gap: 5px; flex-wrap: wrap; margin-bottom: 4px; }}
    .mark-sym {{ font-size: 1.2rem; font-weight: 800; color: var(--accent); line-height: 1; }}
    .mark-label {{ font-size: 0.75rem; font-weight: 600; color: var(--ink-muted); margin-right: auto; }}
    .mark-name {{ font-size: 0.98rem; font-weight: 700; margin-bottom: 4px; }}
    .mark-nums {{ display: flex; flex-wrap: wrap; gap: 6px; font-size: 0.8rem; color: var(--ink-muted); align-items: center; margin-bottom: 6px; }}
    .bar-track {{ width: 100%; height: 5px; background: var(--border-hairline); border-radius: 999px; overflow: hidden; }}
    .bar-fill {{ height: 100%; background: var(--accent); border-radius: 999px; }}
    .value-line {{ font-size: 0.86rem; color: var(--deep-ink); background: var(--deep-bg); border: 1px solid var(--deep-border); border-radius: var(--radius-md); padding: 8px 14px; }}

    /* タブ・サマリーバー・買い目カード */
    .tab-bar {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; border-bottom: 1px solid var(--border-hairline); padding-bottom: 12px; }}
    .tab-btn {{ padding: 7px 14px; border-radius: 999px; border: 1px solid var(--border-strong); background: var(--bg-surface); color: var(--ink-secondary); font-weight: 600; font-size: 0.86rem; cursor: pointer; }}
    .tab-btn.active {{ background: var(--accent); color: #FFFFFF; border-color: var(--accent); }}
    .tab-panel, .sc-panel {{ display: none; }}
    .tab-panel.active, .sc-panel.active {{ display: block; }}
    .plan-summary-bar {{ display: flex; flex-wrap: wrap; gap: 10px 20px; font-size: 0.9rem; color: var(--ink-secondary); background: var(--bg-subtle); padding: 10px 14px; border-radius: var(--radius-md); margin-bottom: 16px; }}
    .sub-block {{ margin-bottom: 18px; }}
    .sub-title {{ font-size: 0.86rem; font-weight: 700; color: var(--ink-primary); margin-bottom: 8px; }}

    .ticket-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; }}
    .ticket-card {{ border: 1px solid var(--border-hairline); border-left: 3px solid var(--accent); border-radius: var(--radius-md); padding: 12px 14px; background: var(--bg-surface); display: flex; flex-direction: column; gap: 6px; }}
    .ticket-head {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
    .ticket-type {{ background: var(--accent); color: #FFFFFF; font-size: 0.72rem; font-weight: 700; padding: 2px 7px; border-radius: 4px; white-space: nowrap; }}
    .ticket-main {{ display: flex; align-items: baseline; justify-content: space-between; gap: 8px; padding-bottom: 6px; border-bottom: 1px dashed var(--border-hairline); }}
    .ticket-sel {{ font-family: var(--font-mono); font-size: 1.15rem; font-weight: 700; color: var(--ink-primary); white-space: nowrap; }}
    .ticket-stake {{ font-size: 1.1rem; font-weight: 700; color: var(--accent); white-space: nowrap; }}
    .ticket-meta {{ font-size: 0.8rem; color: var(--ink-muted); line-height: 1.5; }}
    .ticket-payout {{ margin-top: 2px; color: var(--ink-primary); }}

    /* コールアウト・警告 */
    .callout {{ border-radius: var(--radius-md); padding: 14px 16px; margin-bottom: 16px; font-size: 0.9rem; }}
    .callout-info {{ background: var(--accent-soft); border: 1px solid var(--accent-border); color: #1E3A8A; }}
    .callout-mode2 {{ background: var(--deep-bg); border: 1px solid var(--deep-border); color: var(--deep-ink); }}
    .callout-warn {{ background: var(--warn-bg); border: 1px solid var(--warn-border); color: var(--warn-ink); }}
    .callout-risk {{ background: var(--risk-bg); border: 1px solid var(--risk-border); color: var(--risk-ink); }}
    .callout-title {{ font-weight: 700; margin-bottom: 4px; }}
    .callout p {{ margin: 0 0 6px; color: inherit; }}
    .callout ul {{ margin: 4px 0 0; padding-left: 1.3em; color: inherit; font-size: 0.85rem; }}
    .alert-danger {{ background: var(--risk-bg); color: var(--risk-ink); border: 1.5px solid #F87171; border-radius: var(--radius-md); padding: 12px 16px; margin-bottom: 16px; font-size: 0.9rem; }}

    /* 読み物（思考プロセス） */
    .prose-horse {{ border-left: 2px solid var(--border-strong); padding: 4px 0 4px 14px; margin-bottom: 14px; }}
    .prose-horse h4 {{ margin: 0 0 4px; font-size: 0.95rem; color: var(--ink-primary); }}
    .prose-horse p {{ margin: 0; font-size: 0.92rem; color: var(--ink-secondary); }}

    /* テーブル */
    .table-wrap {{ width: 100%; overflow-x: auto; margin: 10px 0 16px; border: 1px solid var(--border-hairline); border-radius: var(--radius-md); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; text-align: left; min-width: 560px; }}
    th, td {{ padding: 9px 12px; border-bottom: 1px solid var(--border-hairline); vertical-align: middle; }}
    th {{ background: var(--bg-subtle); font-weight: 600; color: var(--ink-primary); white-space: nowrap; }}
    tr:last-child td, tr:last-child th {{ border-bottom: none; }}
    .guide-table {{ min-width: 0; }}
    .guide-th {{ width: 130px; }}
    .guide-td {{ display: flex; flex-wrap: wrap; gap: 6px; }}
    .horse-chip {{ display: inline-flex; align-items: center; gap: 5px; font-size: 0.85rem; font-weight: 600; padding: 2px 8px; border: 1px solid var(--border-hairline); border-radius: 5px; background: var(--bg-surface); }}
    .two-col-tables {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; }}
    .compact-table {{ min-width: 0; font-size: 0.84rem; }}
    .v3-comp-table {{ min-width: 620px; }}
    .v3-comp-table td {{ vertical-align: top; }}
    .badge-sub-row {{ display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }}
    .bet-mini-wrap {{ display: flex; flex-wrap: wrap; gap: 5px; }}
    .bet-mini-chip {{ display: inline-block; font-size: 0.78rem; padding: 2px 7px; border-radius: 4px; background: var(--bg-subtle); border: 1px solid var(--border-hairline); white-space: nowrap; color: var(--ink-primary); }}
    .inline-details {{ margin-top: 5px; font-size: 0.78rem; color: var(--accent); }}
    .inline-details summary {{ cursor: pointer; font-weight: 600; }}
    .audit-kv-table {{ min-width: 0; }}
    .audit-kv-table th {{ width: 170px; }}
    .chip-wrap {{ display: flex; flex-wrap: wrap; gap: 6px; }}
    .row-top {{ background: #F8FAFF; }}
    .row-value {{ background: #F0FDF4; }}
    .source-list {{ font-size: 0.86rem; word-break: break-all; }}
    .site-footer {{ border-top: 1px solid var(--border-hairline); padding: 20px; text-align: center; font-size: 0.82rem; color: var(--ink-muted); }}

    @media (max-width: 900px) {{
      .page-shell {{ grid-template-columns: 1fr; padding: 18px 14px 48px; }}
      .toc-panel {{ position: static; }}
      .hero-card, .report-section {{ padding: 20px 18px; }}
    }}
  </style>
</head>
<body>
  <header class="top-bar">
    <div class="top-bar-inner">
      {portal_link_html}
      <div class="meta-badges">
        <span class="badge badge-deep">競馬予想レポート</span>
        <span class="badge">{esc(race_date)}</span>
        <span class="badge">生成：{esc(generated_at)}</span>
      </div>
    </div>
  </header>

  <div class="page-shell">
    <nav class="toc-panel" aria-label="目次">
      <p class="toc-title">目次</p>
      <ul class="toc-list">
        <li><a class="toc-link" href="#sec-hero"><span class="toc-num">00</span><span>結論サマリー・予想印</span></a></li>
        <li><a class="toc-link" href="#sec-bets-guide"><span class="toc-num">01</span><span>コース別 買い方ガイド</span></a></li>
        <li><a class="toc-link" href="#sec-story"><span class="toc-num">02</span><span>予想の思考プロセス</span></a></li>
        <li><a class="toc-link" href="#sec-strategies"><span class="toc-num">03</span><span>混戦3戦略・決め打ち</span></a></li>
        <li><a class="toc-link" href="#sec-bets-detail"><span class="toc-num">04</span><span>配分詳細テーブル</span></a></li>
        <li><a class="toc-link" href="#sec-matrix"><span class="toc-num">05</span><span>全頭比較マトリクス</span></a></li>
        <li><a class="toc-link" href="#sec-checks"><span class="toc-num">06</span><span>直前確認・リスク</span></a></li>
        <li><a class="toc-link" href="#sec-audit"><span class="toc-num">07</span><span>調査監査パネル</span></a></li>
      </ul>
    </nav>

    <main class="report-main">
      {hero_html}
      {phase_diff_html}
      {course_bets_html}
      {story_html}
      {mixed_strategies_html}

      <section class="report-section" id="sec-bets-detail">
        <div class="section-header">
          <span class="section-num">04</span>
          <h2>買い目・資金配分の詳細テーブル</h2>
        </div>
        {bet_detail_html}
      </section>

      <section class="report-section" id="sec-matrix">
        <div class="section-header">
          <span class="section-num">05</span>
          <h2>全頭スコア・確率校正・期待値（EV）マトリクス</h2>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>順位・印</th><th>枠</th><th>番</th><th>馬名</th><th>単勝オッズ</th>
                {scenario_headers}
                <th>独自勝率</th><th>市場勝率</th><th>ブレンド勝率</th><th>単勝EV</th><th>判定</th>
              </tr>
            </thead>
            <tbody>{metrics_rows}</tbody>
          </table>
        </div>
      </section>

      <section class="report-section" id="sec-checks">
        <div class="section-header">
          <span class="section-num">06</span>
          <h2>直前確認チェックリスト・未確認事項・共倒れリスク</h2>
        </div>
        <h3>未確認データ</h3>
        <ul>{missing_html}</ul>
        <h3>発走 30〜60 分前の確認トリガー</h3>
        <ul>{checks_html}</ul>
        <div class="callout callout-risk" style="margin-top: 14px;">
          <div class="callout-title">この予想が共倒れする典型的な失敗パターン</div>
          <ul>{failure_html}</ul>
        </div>
      </section>

      {audit_panel_html}
    </main>
  </div>

  <footer class="site-footer">
    汎用AI競馬予想ツール（html-publisher 公式テンプレート準拠 ＋ yomiyasu ＋ 物理オッズ遮断）で生成 ／ レースID：{esc(race_id)}
  </footer>

  <script>
    document.querySelectorAll('[data-profile]').forEach(function(btn) {{
      btn.addEventListener('click', function() {{
        var target = btn.getAttribute('data-profile');
        document.querySelectorAll('[data-profile]').forEach(function(b) {{ b.classList.remove('active'); }});
        document.querySelectorAll('[data-profile-panel]').forEach(function(p) {{ p.classList.remove('active'); }});
        btn.classList.add('active');
        var panel = document.querySelector('[data-profile-panel="' + target + '"]');
        if (panel) panel.classList.add('active');
      }});
    }});
    document.querySelectorAll('[data-sc-tab]').forEach(function(btn) {{
      btn.addEventListener('click', function() {{
        var target = btn.getAttribute('data-sc-tab');
        document.querySelectorAll('[data-sc-tab]').forEach(function(b) {{ b.classList.remove('active'); }});
        document.querySelectorAll('[data-sc-panel]').forEach(function(p) {{ p.classList.remove('active'); }});
        btn.classList.add('active');
        var panel = document.querySelector('[data-sc-panel="' + target + '"]');
        if (panel) panel.classList.add('active');
      }});
    }});
  </script>
</body>
</html>
"""

    output_dir.mkdir(parents=True, exist_ok=True)
    report_filename = f"{race_id}-prediction.html"
    out_file = output_dir / report_filename
    out_file.write_text(html_content, encoding="utf-8")

    if publish_portal and PORTAL_REPORTS_DIR.exists():
        portal_file = PORTAL_REPORTS_DIR / report_filename
        portal_file.write_text(html_content, encoding="utf-8")
        source_urls = validation.get("source_urls", [])
        top_horse = horse_metrics[0].get("horse_name", "") if horse_metrics else ""
        summary_text = (
            f"{race_name}（{meta.get('course', '')}{meta.get('surface', '')}{meta.get('distance_m', '')}m）の"
            f"物理オッズ遮断予想レポート。調査充実度{validation.get('completeness_pct', 0)}%／最上位評価：{top_horse}。"
        )
        register_to_portal_manifest(
            race_id=race_id,
            race_name=race_name,
            summary_text=summary_text,
            report_filename=report_filename,
            race_date=race_date,
            source_url=source_urls[0] if source_urls else "",
        )
        return portal_file

    return out_file


def main() -> None:
    """コマンドライン引数を解析して HTML 予想レポートを生成する。"""
    parser = argparse.ArgumentParser(
        description="html-publisher 公式テンプレート準拠の自己完結型 HTML 予想レポートを生成します。"
    )
    parser.add_argument("race_dir", type=Path, help="レースデータフォルダのパス")
    parser.add_argument("--output-dir", type=Path, default=Path("outputs"), help="HTML 出力先フォルダ")
    parser.add_argument(
        "--publish-portal",
        action="store_true",
        help="antigravity-research-kit/reports/ へ出力し manifest.js へ自動登録する",
    )
    args = parser.parse_args()

    out_file = render_html_report(args.race_dir, args.output_dir, publish_portal=args.publish_portal)
    print(f"OK: HTML 予想レポートを生成しました -> {out_file}")


if __name__ == "__main__":
    main()
