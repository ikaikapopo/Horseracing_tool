#!/usr/bin/env python3
"""
Phase 2：レース結果履歴（data/history/results.json）を集計し、
html-publisher 公式テンプレート準拠の「競馬予想・成績ダッシュボード HTML」を生成するスクリプト。

市場オッズ単独 vs 独自のみ vs ブレンド版の Log-loss / Brier スコア比較、
最上位評価馬（◎）の的中率・回収率、累積 ROI、およびパラメータ見直し診断を一覧表示します。

使い方:
    python scripts/render_history_dashboard.py --publish-portal
"""

from __future__ import annotations

import argparse
import html
import json
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_HISTORY_PATH = ROOT_DIR / "data" / "history" / "results.json"
PORTAL_REPORTS_DIR = ROOT_DIR / "antigravity-research-kit" / "reports"
PORTAL_MANIFEST_PATH = PORTAL_REPORTS_DIR / "manifest.js"
DASHBOARD_ID = "keiba-performance-dashboard"
DASHBOARD_FILENAME = "keiba-performance-dashboard.html"


def esc(value: Any) -> str:
    """HTML エスケープ済みの安全な文字列を返す。"""
    if value is None:
        return "-"
    return html.escape(str(value))


def load_history(history_path: Path) -> list[dict[str, Any]]:
    """結果履歴 JSON（リスト形式）を読み込む。存在しない場合は空リストを返す。"""
    if not history_path.exists():
        return []
    with history_path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


def summarize_history(records: list[dict[str, Any]]) -> dict[str, Any]:
    """
    履歴レコード群から累積指標（Log-loss勝率・Brier平均・◎的中率・累積ROI・診断メッセージ）を算出する。
    """
    n = len(records)
    if n == 0:
        return {
            "race_count": 0,
            "beat_market_count": 0,
            "beat_market_rate_pct": 0.0,
            "avg_ll_market": 0.0,
            "avg_ll_llm": 0.0,
            "avg_ll_blend": 0.0,
            "avg_ll_diff": 0.0,
            "avg_bs_market": 0.0,
            "avg_bs_blend": 0.0,
            "top_hit_count": 0,
            "top_hit_rate_pct": 0.0,
            "flat_win_roi_pct": 0.0,
            "total_stake_yen": 0,
            "total_payout_yen": 0,
            "actual_roi_pct": None,
            "diagnosis": "まだ検証済みレースがありません。レース確定後に evaluate_result.py で結果を登録してください。",
        }

    beat_cnt = sum(1 for r in records if r.get("log_loss", {}).get("beat_market"))
    avg_ll_mkt = sum(float(r.get("log_loss", {}).get("market_only", 0.0)) for r in records) / n
    avg_ll_llm = sum(float(r.get("log_loss", {}).get("llm_only", 0.0)) for r in records) / n
    avg_ll_bld = sum(float(r.get("log_loss", {}).get("blended", 0.0)) for r in records) / n
    avg_bs_mkt = sum(float(r.get("brier_score", {}).get("market_only", 0.0)) for r in records) / n
    avg_bs_bld = sum(float(r.get("brier_score", {}).get("blended", 0.0)) for r in records) / n

    top_hits = sum(1 for r in records if r.get("top_predicted_hit"))
    flat_payout = sum(int(r.get("win_payout_per_100", 0)) for r in records if r.get("top_predicted_hit"))
    flat_roi = round((flat_payout / (n * 100)) * 100.0, 1)

    total_stake = sum(int(r.get("betting_summary", {}).get("stake_yen", 0)) for r in records)
    total_payout = sum(int(r.get("betting_summary", {}).get("payout_yen", 0)) for r in records)
    actual_roi = round((total_payout / total_stake) * 100.0, 1) if total_stake > 0 else None

    avg_diff = round(avg_ll_bld - avg_ll_mkt, 5)
    if n < 20:
        trend_word = "現時点では市場オッズを上回る改善傾向です" if avg_diff < 0 else "現時点では市場オッズと同等またはやや劣勢です"
        diagnosis = (
            f"現在 {n} レース分のデータが蓄積されています（統計的判断の目安は 20 レース以上）。"
            f"{trend_word}が、まずは現在のデフォルト設定（独自35%・市場65%・軸70%ライン）のまま紙上検証を継続してください。"
        )
    elif avg_diff < -0.02:
        diagnosis = "20レース以上の蓄積でブレンド版が市場オッズを明確に上回っています。独自比率（35%→40%）の引き上げ検証も視野に入ります。"
    elif avg_diff <= 0.02:
        diagnosis = "ブレンド版と市場オッズが拮抗しています。現行の独自35%・市場65%を維持し、条件別の強み・弱みを分析してください。"
    else:
        diagnosis = "市場オッズに対してLog-lossが悪化傾向です。独自勝率の重み（alpha）を 0.20〜0.25 へ引き下げるか、4軸採点基準の見直しを推奨します。"

    return {
        "race_count": n,
        "beat_market_count": beat_cnt,
        "beat_market_rate_pct": round((beat_cnt / n) * 100.0, 1),
        "avg_ll_market": round(avg_ll_mkt, 5),
        "avg_ll_llm": round(avg_ll_llm, 5),
        "avg_ll_blend": round(avg_ll_bld, 5),
        "avg_ll_diff": avg_diff,
        "avg_bs_market": round(avg_bs_mkt, 6),
        "avg_bs_blend": round(avg_bs_bld, 6),
        "top_hit_count": top_hits,
        "top_hit_rate_pct": round((top_hits / n) * 100.0, 1),
        "flat_win_roi_pct": flat_roi,
        "total_stake_yen": total_stake,
        "total_payout_yen": total_payout,
        "actual_roi_pct": actual_roi,
        "diagnosis": diagnosis,
    }


def register_dashboard_to_manifest(summary: dict[str, Any]) -> bool:
    """
    html-publisher 規約に従い、antigravity-research-kit/reports/manifest.js へ
    成績ダッシュボードを登録（未登録時のみ先頭追加）する。
    """
    if not PORTAL_MANIFEST_PATH.exists():
        return False

    text = PORTAL_MANIFEST_PATH.read_text(encoding="utf-8")
    if f'id: "{DASHBOARD_ID}"' in text:
        return True

    today = datetime.now().strftime("%Y-%m-%d")
    summary_text = (
        f"蓄積レース数 {summary['race_count']}件の市場オッズ比較（Log-loss・Brierスコア）と"
        f"◎本命的中率（{summary['top_hit_rate_pct']}%）・回収率の振り返りダッシュボード。"
    )
    entry = (
        "  {\n"
        f'    id: "{DASHBOARD_ID}",\n'
        '    title: "競馬予想・成績＆検証ダッシュボード",\n'
        f'    summary: {json.dumps(summary_text, ensure_ascii=False)},\n'
        f'    file: "reports/{DASHBOARD_FILENAME}",\n'
        '    mode: "deep",\n'
        '    category: "競馬予想レポート",\n'
        '    tags: ["成績ダッシュボード", "Log-loss検証", "回収率"],\n'
        f'    date: "{today}",\n'
        '    sourceUrl: ""\n'
        "  },\n"
    )
    for marker in ("window.REPORT_MANIFEST = [\r\n", "window.REPORT_MANIFEST = [\n"):
        if marker in text:
            updated = text.replace(marker, marker + entry, 1)
            PORTAL_MANIFEST_PATH.write_text(updated, encoding="utf-8", newline="\n")
            return True
    return False


def render_dashboard(
    history_path: Path = DEFAULT_HISTORY_PATH,
    output_dir: Path = Path("outputs"),
    publish_portal: bool = False,
) -> Path:
    """
    結果履歴を集計し、html-publisher 公式テンプレート準拠の成績ダッシュボード HTML を生成する。
    """
    records = load_history(history_path)
    summary = summarize_history(records)
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M")

    actual_roi_str = f"{summary['actual_roi_pct']:.1f}%" if summary["actual_roi_pct"] is not None else "記録なし"
    diff_sign = "+" if summary["avg_ll_diff"] > 0 else ""
    diff_cls = "tag-good" if summary["avg_ll_diff"] < 0 else "tag-warn"

    rows: list[str] = []
    for r in reversed(records):
        ll = r.get("log_loss", {})
        bs = r.get("brier_score", {})
        bet = r.get("betting_summary", {})
        beat = bool(ll.get("beat_market"))
        beat_badge = "<span class='inline-tag tag-good'>市場に勝利</span>" if beat else "<span class='inline-tag tag-warn'>市場に劣後</span>"
        hit_badge = "<span class='inline-tag tag-good'>的中</span>" if r.get("top_predicted_hit") else "<span class='inline-tag tag-muted'>不的中</span>"
        roi_val = bet.get("roi_pct")
        roi_text = f"{roi_val:.1f}%" if isinstance(roi_val, (int, float)) else "-"
        rows.append(
            f"<tr>"
            f"<td><strong>{esc(r.get('race_name'))}</strong><div class='muted-note'>{esc(r.get('race_id'))}</div></td>"
            f"<td>{esc(r.get('winner_number'))}番（単勝 {r.get('win_payout_per_100', 0):,}円）</td>"
            f"<td>{esc(r.get('top_predicted_number'))}番 {esc(r.get('top_predicted_name'))} {hit_badge}</td>"
            f"<td>{ll.get('market_only', 0):.4f}</td>"
            f"<td><strong>{ll.get('blended', 0):.4f}</strong></td>"
            f"<td>{beat_badge}</td>"
            f"<td>{bs.get('blended', 0):.5f}</td>"
            f"<td>{bet.get('stake_yen', 0):,}円 → {bet.get('payout_yen', 0):,}円（{esc(roi_text)}）</td>"
            f"</tr>"
        )
    table_body = "".join(rows) if rows else "<tr><td colspan='8'>まだ検証済みレースが登録されていません。</td></tr>"

    portal_link = (
        '<a class="back-link" href="../index.html">← 一覧ポータルへ戻る</a>'
        if publish_portal
        else '<span class="back-link">汎用AI競馬予想 成績ダッシュボード</span>'
    )

    html_content = f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>競馬予想・成績＆検証ダッシュボード</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+JP:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
  <style>
    :root {{
      --bg-canvas: #F8FAFC; --bg-surface: #FFFFFF; --bg-subtle: #F1F5F9;
      --ink-primary: #0F172A; --ink-secondary: #334155; --ink-muted: #475569;
      --border-hairline: #E2E8F0; --accent: #1D4ED8;
      --deep-bg: #ECFDF5; --deep-ink: #047857; --deep-border: #A7F3D0;
      --warn-bg: #FFFBEB; --warn-ink: #92400E; --warn-border: #FDE68A;
      --font-sans: "IBM Plex Sans JP", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      --radius-sm: 4px; --radius-md: 8px; --radius-lg: 12px;
    }}
    *, *::before, *::after {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: var(--font-sans); font-size: 15.5px; line-height: 1.8; color: var(--ink-primary); background: var(--bg-canvas); }}
    .top-bar {{ background: var(--bg-surface); border-bottom: 1px solid var(--border-hairline); position: sticky; top: 0; z-index: 20; }}
    .top-bar-inner {{ max-width: 1180px; margin: 0 auto; padding: 12px 20px; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }}
    .back-link {{ font-size: 0.9rem; font-weight: 600; color: var(--accent); text-decoration: none; }}
    .badge {{ display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 0.8rem; font-weight: 600; background: var(--deep-bg); color: var(--deep-ink); border: 1px solid var(--deep-border); }}
    .page-shell {{ max-width: 1180px; margin: 0 auto; padding: 28px 20px 64px; display: grid; grid-template-columns: 232px minmax(0, 1fr); gap: 28px; align-items: start; }}
    .toc-panel {{ position: sticky; top: 70px; background: var(--bg-surface); border: 1px solid var(--border-hairline); border-radius: var(--radius-lg); padding: 16px; }}
    .toc-title {{ margin: 0 0 10px; font-size: 0.78rem; font-weight: 700; color: var(--ink-muted); }}
    .toc-list {{ list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 5px; }}
    .toc-link {{ display: flex; gap: 8px; font-size: 0.86rem; color: var(--ink-secondary); text-decoration: none; padding: 5px 7px; border-radius: var(--radius-sm); }}
    .toc-link:hover {{ background: var(--bg-subtle); color: var(--accent); }}
    .toc-num {{ font-family: var(--font-mono); font-size: 0.76rem; color: var(--ink-muted); }}
    .report-main {{ display: flex; flex-direction: column; gap: 24px; min-width: 0; }}
    .hero-card, .report-section {{ background: var(--bg-surface); border: 1px solid var(--border-hairline); border-radius: var(--radius-lg); padding: 28px 32px; }}
    .hero-card h1 {{ margin: 0 0 10px; font-size: 1.65rem; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin: 16px 0; }}
    .kpi-card {{ background: var(--bg-subtle); border: 1px solid var(--border-hairline); border-radius: var(--radius-md); padding: 14px 16px; }}
    .kpi-label {{ font-size: 0.78rem; color: var(--ink-muted); font-weight: 600; }}
    .kpi-value {{ font-size: 1.45rem; font-weight: 700; color: var(--ink-primary); margin-top: 2px; }}
    .kpi-sub {{ font-size: 0.78rem; color: var(--ink-muted); }}
    .research-question {{ background: var(--bg-subtle); border-left: 4px solid var(--deep-ink); padding: 14px 18px; border-radius: 0 var(--radius-md) var(--radius-md) 0; font-size: 0.92rem; }}
    .research-question strong {{ display: block; color: var(--deep-ink); margin-bottom: 4px; }}
    .section-header {{ display: flex; align-items: baseline; gap: 10px; margin-bottom: 16px; padding-bottom: 10px; border-bottom: 1px solid var(--border-hairline); }}
    .section-num {{ font-family: var(--font-mono); font-size: 0.84rem; font-weight: 600; color: var(--deep-ink); background: var(--deep-bg); padding: 2px 8px; border-radius: var(--radius-sm); }}
    .report-section h2 {{ margin: 0; font-size: 1.2rem; }}
    .table-wrap {{ width: 100%; overflow-x: auto; border: 1px solid var(--border-hairline); border-radius: var(--radius-md); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.86rem; text-align: left; min-width: 720px; }}
    th, td {{ padding: 10px 12px; border-bottom: 1px solid var(--border-hairline); vertical-align: middle; }}
    th {{ background: var(--bg-subtle); font-weight: 600; white-space: nowrap; }}
    tr:last-child td {{ border-bottom: none; }}
    .inline-tag {{ display: inline-block; padding: 1px 7px; border-radius: 4px; font-size: 0.76rem; font-weight: 600; white-space: nowrap; }}
    .tag-good {{ background: var(--deep-bg); color: var(--deep-ink); }}
    .tag-warn {{ background: var(--warn-bg); color: var(--warn-ink); }}
    .tag-muted {{ background: var(--bg-subtle); color: var(--ink-muted); }}
    .muted-note {{ font-size: 0.78rem; color: var(--ink-muted); }}
    .site-footer {{ border-top: 1px solid var(--border-hairline); padding: 20px; text-align: center; font-size: 0.82rem; color: var(--ink-muted); }}
    @media (max-width: 900px) {{ .page-shell {{ grid-template-columns: 1fr; }} .toc-panel {{ position: static; }} }}
  </style>
</head>
<body>
  <header class="top-bar">
    <div class="top-bar-inner">
      {portal_link}
      <span class="badge">更新：{esc(generated_at)}</span>
    </div>
  </header>

  <div class="page-shell">
    <nav class="toc-panel" aria-label="目次">
      <p class="toc-title">目次</p>
      <ul class="toc-list">
        <li><a class="toc-link" href="#sec-kpi"><span class="toc-num">00</span><span>累積成績サマリー</span></a></li>
        <li><a class="toc-link" href="#sec-diag"><span class="toc-num">01</span><span>パラメータ自動診断</span></a></li>
        <li><a class="toc-link" href="#sec-log"><span class="toc-num">02</span><span>レース別 検証履歴</span></a></li>
      </ul>
    </nav>

    <main class="report-main">
      <section class="hero-card" id="sec-kpi">
        <h1>競馬予想・成績＆検証ダッシュボード</h1>
        <p style="margin:0;color:var(--ink-secondary);">オッズ物理遮断モデルの「市場オッズ単独に対する優位性（Log-loss・Brierスコア）」と回収率の累積記録です。</p>
        <div class="kpi-grid">
          <div class="kpi-card">
            <div class="kpi-label">検証済みレース数</div>
            <div class="kpi-value">{summary['race_count']} 戦</div>
            <div class="kpi-sub">目安：20戦で統計診断</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">市場オッズ勝率（Log-loss）</div>
            <div class="kpi-value">{summary['beat_market_rate_pct']:.1f}%</div>
            <div class="kpi-sub">{summary['beat_market_count']}勝 / {summary['race_count']}戦（平均差 <span class="inline-tag {diff_cls}">{diff_sign}{summary['avg_ll_diff']:.4f}</span>）</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">◎本命 単勝的中率</div>
            <div class="kpi-value">{summary['top_hit_rate_pct']:.1f}%</div>
            <div class="kpi-sub">{summary['top_hit_count']}的中 ／ 100円均等回収率 {summary['flat_win_roi_pct']:.1f}%</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">累積回収率（ROI）</div>
            <div class="kpi-value">{esc(actual_roi_str)}</div>
            <div class="kpi-sub">投資 {summary['total_stake_yen']:,}円 → 払戻 {summary['total_payout_yen']:,}円</div>
          </div>
        </div>
      </section>

      <section class="report-section" id="sec-diag">
        <div class="section-header">
          <span class="section-num">01</span>
          <h2>モデル精度比較とパラメータ自動診断</h2>
        </div>
        <div class="research-question">
          <strong>自動診断コメント</strong>
          {esc(summary['diagnosis'])}
        </div>
        <div class="table-wrap" style="margin-top: 16px;">
          <table style="min-width: 480px;">
            <thead><tr><th>モデル</th><th>平均 Log-loss（低いほど優秀）</th><th>平均 Brier スコア（低いほど優秀）</th></tr></thead>
            <tbody>
              <tr><td>市場オッズ単独</td><td>{summary['avg_ll_market']:.5f}</td><td>{summary['avg_bs_market']:.6f}</td></tr>
              <tr><td>AI独自評価のみ（オッズ遮断）</td><td>{summary['avg_ll_llm']:.5f}</td><td>-</td></tr>
              <tr><td><strong>ブレンド版（独自35%＋市場65%）</strong></td><td><strong>{summary['avg_ll_blend']:.5f}</strong></td><td><strong>{summary['avg_bs_blend']:.6f}</strong></td></tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="report-section" id="sec-log">
        <div class="section-header">
          <span class="section-num">02</span>
          <h2>レース別 検証履歴一覧</h2>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>レース</th><th>1着結果</th><th>◎本命予想</th>
                <th>市場LL</th><th>ブレンドLL</th><th>市場比較</th><th>Brier</th><th>収支（ROI）</th>
              </tr>
            </thead>
            <tbody>{table_body}</tbody>
          </table>
        </div>
      </section>
    </main>
  </div>

  <footer class="site-footer">
    汎用AI競馬予想ツール（Phase 2 成績ダッシュボード）で生成 ／ データ元：data/history/results.json
  </footer>
</body>
</html>
"""

    output_dir.mkdir(parents=True, exist_ok=True)
    out_file = output_dir / DASHBOARD_FILENAME
    out_file.write_text(html_content, encoding="utf-8")

    if publish_portal and PORTAL_REPORTS_DIR.exists():
        portal_file = PORTAL_REPORTS_DIR / DASHBOARD_FILENAME
        portal_file.write_text(html_content, encoding="utf-8")
        register_dashboard_to_manifest(summary)
        return portal_file

    return out_file


def main() -> None:
    """コマンドライン引数を解析して成績ダッシュボード HTML を生成する。"""
    parser = argparse.ArgumentParser(description="レース結果履歴から成績ダッシュボード HTML を生成します。")
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY_PATH, help="結果履歴 JSON のパス")
    parser.add_argument("--output-dir", type=Path, default=Path("outputs"), help="HTML 出力先フォルダ")
    parser.add_argument(
        "--publish-portal",
        action="store_true",
        help="antigravity-research-kit/reports/ へ出力し manifest.js へ自動登録する",
    )
    args = parser.parse_args()

    out_file = render_dashboard(history_path=args.history, output_dir=args.output_dir, publish_portal=args.publish_portal)
    print(f"OK: 成績ダッシュボードを生成しました -> {out_file}")


if __name__ == "__main__":
    main()
