# ARCHITECTURE

Newspicks の構成説明（ブラックボックス解消用）。`docs/` は GitHub Pages で公開されるため、本ファイルはリポジトリ直下に置いている。

## ファイル一覧

| パス | 役割 | いつ動くか |
|---|---|---|
| `.github/workflows/newspick.yml` | 本体。ニュース収集→Notion転記→HTML生成→X下書き | 毎日 07:00 JST（cron）/ 手動 |
| `.github/workflows/newspick-heal.yml` | 失敗時の自動対応、成功時の Issue 自動クローズ | Newspick Daily 完了のたび |
| `scripts/newspick.py` | 収集・AI分析・Notion転記・検証・status JSON出力 | newspick.yml の collect ジョブ |
| `scripts/newspick_verify.py` | Notion ページの検証・再試行（最大3回） | newspick.py から呼出 |
| `scripts/newspick_html.py` | Top Pick の HTML と `docs/index.html` 生成 | newspick.py から呼出 |
| `scripts/x_draft_generator.py` | X 投稿下書きを Notion に追記 | newspick.yml の x_draft ジョブ |
| `scripts/heal/classify_failure.py` | 失敗ログのルールベース分類（秘密情報はマスク） | heal ワークフロー内 |
| `scripts/heal/upsert_issue.sh` | action-required Issue の作成/追記（重複防止） | heal ワークフロー内 |
| `scripts/heal/samples/*.log` | 分類器の動作確認用擬似ログ | 手動テスト時 |
| `docs/` | 公開 HTML（GitHub Pages、bot が自動コミット） | newspick.yml が更新 |
| `newspick_status.json` | 実行結果（artifact `newspick-status`、30日保持） | 実行ごとに生成 |

## 1日の流れ

```
07:00 JST  Newspick Daily 起動
  collect:  収集(RSS/arXiv) -> Gemini分析 -> Notionページ作成 -> 検証(最大3回)
            -> HTML生成 -> docs/ を bot が commit&push -> status JSON を artifact 保存
  x_draft:  (collect成功後) X下書きを Notion に追記
完了 -> Newspick Heal 起動
  成功: open な action-required Issue があれば「復旧しました」コメント+クローズ
  失敗: 下記「失敗時のサイクル」へ
```

## 失敗時のサイクル

```
Newspick Daily 失敗
  -> ログ取得(gh run view --log-failed) + status artifact
  -> classify_failure.py で分類
     |- transient (timeout/5xx/一時429)
     |     run_attempt=1 -> 失敗ジョブを1回だけ自動再実行
     |     再実行後も失敗 -> Issue「[要確認] 一時障害が継続」
     |- notion_auth / notion_schema / gemini_auth / gemini_quota
     |     -> Issue「[要対応] ...」(原因・証拠・手順・run URL)。同題の open Issue があればコメント追記
     |- code_error / gemini_model / verify_failed
     |     Claude系Secretあり & 本日未試行 -> Claude Code が修正 -> ブランチ heal/<run_id> で PR
     |         + Issue「[要確認] 自動修正PRをレビューしてマージ」
     |     Secretなし -> Issue「[要対応] コード修正が必要（自動修正は未設定）」
     |- unknown -> Issue「[要確認] 原因不明」
  -> 人間が対応/PRマージ -> 次の run が成功 -> Issue 自動クローズ
```

制約: main へは直 push しない（修正は必ず PR）。自動修復は同日1回まで。再実行は1回まで。

## 環境変数・Secrets（名前のみ）

| 名前 | 種別 | 用途 |
|---|---|---|
| `GEMINI_API_KEY` | Secret | Gemini API |
| `NOTION_API_KEY` | Secret | Notion Integration |
| `NOTION_DATABASE_ID` | Secret | 転記先DB |
| `HTML_BASE_URL` | Variable(任意) | 公開HTMLのベースURL |
| `CLAUDE_CODE_OAUTH_TOKEN` または `ANTHROPIC_API_KEY` | Secret(任意) | 自動修正PR（未設定なら Issue 通知のみ） |
| `GEMINI_MODEL` / `SCHEDULE_TIME` | 環境変数(任意) | ローカル実行時の設定 |
| `GITHUB_TOKEN` | 自動 | gh CLI / push |

## 人間が行う作業

- 初回: 上記 Secrets の登録、Pages 設定（Branch main / `/docs`）
- 自動修正を使う場合: `claude setup-token` で発行したトークンを `CLAUDE_CODE_OAUTH_TOKEN` に登録、Settings > Actions > General > "Allow GitHub Actions to create and approve pull requests" を有効化
- Issue（action-required）が来たとき: 本文の手順に従いキー再発行/共有再設定/クォータ対応
- 自動修正PR（review-requested）が来たとき: 差分をレビューしてマージ
- 年1程度: APIキー・モデル名の期限/廃止確認
