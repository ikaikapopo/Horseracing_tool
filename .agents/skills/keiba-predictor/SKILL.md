---
name: keiba-predictor
description: >-
  物理的オッズ遮断（Stage A）とPythonによる確率校正・市場ブレンド・EV配分（Stage B）、
  自己完結型HTML出力（Stage C）、および市場比較検証（Stage D）を実行する汎用競馬予想スキル。
  ユーザーがレース名・URL・予算を指定して競馬予想や紙上検証を求めたときに使用する。
---

# Keiba Predictor（物理オッズ遮断・多層推論競馬予想スキル）

`docs/requirements.json`（v2.0）に基づく標準実行手順です。
**私的利用の範囲に厳格に限定**し、オッズによるアンカリングバイアスと LLM の計算ミスを構造的に防ぎます。

---

## 実行前チェック（不足情報の事前質問ルール）

ユーザーから競馬予想の依頼を受けた際、以下の **4つの必要事項** が揃っていない場合は、**推測で勝手に進めず、まず日本語で簡潔に質問し直して確認をとってから** Stage 0 を開始する。

1. **対象レース**：レース名、または netkeiba の該当レース出馬表URL（例：`https://race.netkeiba.com/race/shutuba.html?race_id=...`）
2. **予算**：1レースの上限予算（100円単位。未指定のままデフォルト `3,000円` で進めてよいか確認）
3. **ブラウザのリモート操作の許可**：ブラウザ自動取得（Chrome DevTools）を許可するか、手動貼り付け／`inbox/` 投入で行うか
4. **実施タイミング**：枠順確定（`pre_entry`）／前日予想（`pre_day`）／発走30〜60分前の直前更新（`pre_race`）

---

## 絶対厳守ルール

1. **物理的オッズ遮断**：Stage A（能力評価・シナリオ分岐・4軸採点）では、必ず `prepare_inputs.py` が生成した `race_input_blind.json` のみを参照する。オッズ・人気・市場支持率を参照してはならない。
2. **規約・認証の尊重**：netkeiba 等へのブラウザアクセスは 1 レースあたり 3〜5 ページ以内の人間と同等のペースにとどめる。ログイン壁・CAPTCHA・ブロックが出た場合は自動突破せず、手動ログイン待機または `inbox/` 投入のフォールバックへ切り替える。
3. **結果非参照テスト時のルール**：終了済みレースで検証する場合は、結果ページを開かず出馬表とオッズのみ取得し、着順が画面に混入していない状態で `race_input_full.json` を作成する。
4. **推測禁止**：入力 JSON にない戦績・調教時計・当日馬体重・馬場状態は推測せず「未確認」と明記する。

---

## 実行手順（Stage 0 〜 Stage D）

### Stage 0：徹底調査・入力取得とオッズ物理分離（調査省略禁止）
1. レース名（例：`2026年 有馬記念`）または URL と予算（未指定時は `3000` 円）を受け取り、保存先フォルダ `data/races/YYYY-MM-DD-<slug>/` を決める。
2. 以下の **4 種類の一次情報** を省略せず必ず収集する（取得不可時のみユーザーへ本文貼り付けまたは `inbox/` 配置を案内）：
   - **出馬表とオッズ（`shutuba.html`）**：枠番・馬番・馬名・性齢・斤量・騎手・厩舎・馬体重・単勝オッズ・人気・天候・馬場状態。
   - **全出走馬の過去 3〜5 走（`shutuba_past.html`）**：前走 1 走だけで済ませてはならない。最低 3 走分（キャリア 2 戦以下の若馬は全走）の日付・レース名・距離・馬場・着順・タイム差・通過順位・上がり 3F・ブリンカー有無を取得する。
   - **全出走馬の血統（`sire` 父・`dam_sire` 母父）とコース・距離実績**：馬柱や Web 検索から必ず取得する。
   - **対象レースの過去 10 年傾向 6 項目**（`period`, `popularity_rule`, `bracket_rule`, `running_style_rule`, `rotation_rule`, `age_rule`, `bloodline_rule`）および調教概要（取得不可の項目のみ「未確認」と明記）。
3. 取得結果を `data/races/YYYY-MM-DD-<slug>/race_input_full.json` に保存する。
4. 以下の Python コマンドで **調査品質ゲート（デフォルト厳格モード）** とオッズ物理除去を実行する：
   ```powershell
   python scripts/prepare_inputs.py data/races/YYYY-MM-DD-<slug>/race_input_full.json
   ```
   - 過去 3 走未満・血統未取得・過去 10 年傾向 6 項目の欠損が 1 つでもあればエラーで停止する。**品質ゲートを通過するまで追加調査を行い、通過せずに Stage A へ進んではならない。**
   - 通過すると `race_input_blind.json` と `validation_summary.json`（調査充実度 % 付き）が生成される。

### Stage A：オッズ遮断の多層推論（LLM）
**必ず `race_input_blind.json` のみを読み込み**、以下の順で分析して `data/races/YYYY-MM-DD-<slug>/blind_evaluation.json` に保存する。

1. **フェーズ 1（5 視点の事実整理）**：
   - ① コース・枠順・馬場状態
   - ② 展開・ペースシミュレーション
   - ③ 近走内容・レースレベル（着順だけでなくタイム差・上がり 3F・不利）
   - ④ コンディション・人的要因（調教・ローテ・騎手・厩舎）
   - ⑤ 血統・適性フィルター（道悪・急坂・消耗戦など物理条件と噛み合う場合のみ加点）
2. **フェーズ 2（2 パターン・シナリオ分岐）**：
   - 勝敗を分ける最大の不確定要素で `scenario_A` / `scenario_B` を定義し、生起確率（合計 1.0）と展開イメージ・成立条件を記載する。
3. **フェーズ 3（4 評価軸ルーブリック採点）**：
   - シナリオごとに全出走馬を次の 4 軸で採点する：
     - `base_ability`（0〜40 点）：地力・レース格・タイム差・上がり 3F
     - `pace_course_fit`（0〜30 点）：想定ペース × 脚質・枠順・コース適性・条件付き血統
     - `risk_penalty`（0〜-20 点）：過去傾向割引・外枠ロス・包まれ危険・調教/ローテ不安
     - `undervalued_bonus`（0〜+15 点）：前走不利・得意条件替わり・騎手強化・斤量恩恵
   - あわせて `pre_race_checks`（発走 30〜60 分前チェック項目）と `failure_patterns`（共倒れリスク）を記録する。

### Stage B：オッズ開示・確率校正・EV 判定・資金配分（Python）
`blind_evaluation.json` を保存したあと、初めて `race_input_full.json` のオッズと結合して Python で確定計算を実行する：
```powershell
python scripts/calculate_ev_and_bets.py data/races/YYYY-MM-DD-<slug> --budget 3000
```
- 独自勝率のソフトマックス正規化（全頭合計 100%）、市場勝率逆算、Bill Benter 型ブレンド（デフォルト：独自 35%＋市場 65%）、単勝 EV、合成オッズ、トリガミ判定、100 円単位の傾斜配分、および見送り（0 円）判定が `ev_and_allocation.json` に出力される。
- 具体的な 3 連複フォーメーション等の買い目オッズが揃っている場合は、`blind_evaluation.json` の `bet_candidates_by_scenario` にオッズ付きで記載して再実行すると、シナリオ別に 100 円単位配分が確定する。

### Stage C：日本語推敲（yomiyasu 必須ルール）＆ HTML 生成
- Stage B の計算結果を確認したあと、`blind_evaluation.json` に **`narrative_analysis`**（`race_overview`, `top_horses`, `market_gap`, `final_decision`）を **敬体（「です・ます」調）で統一した自然な読み物** として書き下ろす（データ用の体言止めメモや内部変数名 `scenario_A` を混ぜないこと）。
- **`yomiyasu` 導入時の必須ルール（AIっぽい硬さの排除）**：
  - `.agents/skills/yomiyasu/` または `antigravity-research-kit/.agents/skills/yomiyasu/` が存在する場合、**必ず `yomiyasu` スキル（`SKILL.md` の手順および `yomiyasu_lint.py --doc-type article --reader general`）を使ってレポート全文を推敲・検査してから HTML を出力すること。**
  - プロジェクト直下の `.yomiyasu-words/flag.txt`（競馬ツール専用の禁止語・言い換え辞書）で検出された硬い表現はすべて日常語へ直すこと。
  - **文章作成時の 3 原則**：① 一般の競馬ファンが読んで一発で分かる日常語を使う（`--reader general`）、② **1文1情報・括弧は1文に1つまで**（情報を詰め込まず2文に分ける）、③ `yomiyasu_lint.py` が `error 0 / warn 0` でも、最後に必ず人間目線で1回読み直して不自然な硬さを整えること。
- 以下のコマンドを実行する：
  ```powershell
  python scripts/render_report.py data/races/YYYY-MM-DD-<slug> --publish-portal
  ```
- このコマンドにより以下がすべて自動実行される：
  1. 環境に **`yomiyasu`（`yomiyasu_lint.py`）** が存在する場合、レポート全文の日本語機械チェックを自動実行し、監査パネルへ結果を刻印（`error` 発生時は自動警告）
  2. **調査エビデンス（自動監査パネル）**・全頭調査完了チェック表・オッズ物理遮断 SHA-256 証拠の埋め込み
  3. 自己完結型 HTML 出力（`outputs/` および `--publish-portal` 指定時はポータルへ自動登録）
- ユーザーへレポートのリンク・要約を報告する。

### Stage D：レース後の答え合わせ・成績ダッシュボード更新（Phase 2）
レース確定後、1 着馬番と払戻金を登録して「市場オッズ単独 vs 独自のみ vs ブレンド版」の Log-loss・Brier スコア・回収率を記録し、成績ダッシュボードを更新する：
```powershell
python scripts/evaluate_result.py data/races/YYYY-MM-DD-<slug> --winner <1着馬番> --win-payout <単勝払戻> --stake <投資額> --payout <払戻額>
python scripts/render_history_dashboard.py --publish-portal
```
→ `data/history/results.json` に蓄積され、ポータル上の「競馬予想・成績＆検証ダッシュボード」へ自動反映される。

### 発走 30〜60 分前の直前差分更新（Phase 2）
当日の馬場・馬体重・直前オッズ（単勝・複勝）が確定したら、スナップショット保存付きで差分更新し、レポートを再生成する：
```powershell
python scripts/update_race_phase.py data/races/YYYY-MM-DD-<slug> --phase pre_race --track-condition 良 --weather 晴 --patch inbox/pre_race_patch.json
python scripts/render_report.py data/races/YYYY-MM-DD-<slug> --publish-portal
```
