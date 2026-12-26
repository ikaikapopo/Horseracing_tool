# 汎用AI競馬予想ツール 使い方ガイド（Phase 2 対応版）

このドキュメントは、**netkeiba の出馬表URLを使った初回予想から、発走直前の差分更新、レース後の成績振り返りまで** を迷わず実行するための実用ガイドです。

---

## 1. 基本の依頼方法（チャットで伝えること）

チャットで予想を依頼するときは、以下の **4点** を伝えてください。

1. **netkeiba の該当レース出馬表URL**（またはレース名）
   - 例：`https://race.netkeiba.com/race/shutuba.html?race_id=YYYYXXXXXXXX`
2. **今回の予算**（100円単位・例：`3,000円`）
3. **ブラウザのリモート操作を許可するかどうか**
   - 許可する場合：「ブラウザ操作OK」と伝える（Antigravity のブラウザ機能で出馬表・馬柱・オッズを取得します）
   - 許可しない／接続できない場合：画面のテキストをチャットに貼るか、`inbox/` フォルダへ保存して渡します
4. **タイミング**
   - `枠順確定（木・金曜）` / `前日予想（土曜夜）` / `発走直前アップデート（30〜60分前）`

> **不足情報がある場合の動作**
> 上記の4点（特に URL・予算・ブラウザ操作の可否）が不足している場合、AI は勝手に推測して進めず、**実行前に必ず日本語で質問し直します**。

### チャットでの依頼例（コピペ用）
```text
https://race.netkeiba.com/race/shutuba.html?race_id=YYYYXXXXXXXX
予算は 3,000円、前日予想でお願いします。ブラウザのリモート操作は許可します。
```

---

## 2. ブラウザのリモート操作の許可とフォールバック

### ブラウザ操作を許可する場合
- Antigravity のブラウザ連携（Chrome DevTools）の許可ダイアログが出たら **許可** を選択してください。
- 利用規約とサーバー負荷に配慮し、1レースあたり **3〜5ページ以内** の人間と同等のペースでのみ閲覧します。
- ログイン壁や CAPTCHA（ロボット確認画面）が出た場合は、自動突破は行わず停止しますので、画面上で手動操作したあとに「ログイン完了したよ」と伝えてください。

### ブラウザ接続ができない・使わない場合（安全なフォールバック）
- 以下のどちらかで同じ品質の予想を実行できます：
  1. netkeiba の出馬表・馬柱・オッズをコピーしてチャットに貼り付ける
  2. `inbox/` フォルダへテキストまたは JSON を保存し、「`inbox/` のデータで予想して」と伝える

---

## 3. 1レースの標準運用フロー（3段階＋答え合わせ）

### Step 1：初回予想（枠順確定〜前日夜）
1. チャットで URL・予算・ブラウザ操作可否を伝える
2. AI が全頭の過去3〜5走・血統・過去10年傾向を調査し、オッズを物理遮断した状態で予想を実行
3. HTMLレポートが生成され、ポータル（`antigravity-research-kit/index.html`）へ自動登録されます
   - **安全／標準／高配当の3コース別買い方ガイド** と **おすすめ予算の提案**、**混戦3戦略**、**思考プロセス（読み物）** をブラウザで確認できます

### Step 2：発走 30〜60 分前の直前アップデート（Phase 2 機能）
当日の馬場状態・馬体重・直前オッズ（単勝＋任意の複勝）を反映し、前日からの変化を比較します。

```powershell
# 例：当日の馬場・天候・直前オッズ／馬体重パッチを反映して差分サマリーを作成
python scripts/update_race_phase.py data/races/YYYY-MM-DD-sample-race --phase pre_race --track-condition 良 --weather 晴 --patch inbox/pre_race_patch.json

# 更新後のHTMLレポートを再生成（前日→直前の差分パネルが自動表示されます）
python scripts/render_report.py data/races/YYYY-MM-DD-sample-race
```

- 更新前のデータは `data/races/<レース>/snapshots/` へ自動バックアップされます。
- 馬体重が **±10kg 以上** 変動した馬がいると、レポート最上部に自動で警告が表示されます。

### Step 3：レース後の答え合わせ＆成績ダッシュボード更新
レース確定後、1着馬番と払戻金を登録して市場オッズとの精度比較（Log-loss・Brierスコア・回収率）を記録します。

```powershell
# 結果を履歴（data/history/results.json）へ記録
python scripts/evaluate_result.py data/races/YYYY-MM-DD-sample-race --winner 1 --win-payout 450 --stake 3000 --payout 0

# 成績＆検証ダッシュボードHTMLを更新してポータルへ反映
python scripts/render_history_dashboard.py --publish-portal
```

---

## 4. レポートとダッシュボードの閲覧方法
- `outputs/` フォルダに生成された HTML ファイル（またはポータル連携時は `antigravity-research-kit/index.html`）をダブルクリックしてブラウザで開きます。
- またはチャットで **「ブラウザで開いて」** と伝えてください。

---

## 5. 任意アドオン（外部スキル）の追加ダウンロード（お好みで）
本ツールは単体で動作しますが、文章の機械チェックや深掘り調査を強化したい方は、以下のオープンソース（MIT License）をプロジェクト直下で追加導入できます。

- **`yomiyasu`（日本語チェック）**：https://github.com/nanaism/yomiyasu
  ```bash
  git clone https://github.com/nanaism/yomiyasu.git .agents/skills/yomiyasu
  ```
- **`imozuru`（一次情報リサーチ）**：https://github.com/MaryCache/imozuru
  ```bash
  git clone https://github.com/MaryCache/imozuru.git .agents/skills/imozuru
  ```
