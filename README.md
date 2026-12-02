# Newspicks

毎日 07:00 JST に AI 関連ニュースを自動収集し、Notion に転記するツール。
GitHub Actions で動作するため、PC の電源状態に依存しません。

## セットアップ

### 1. GitHub Secrets の設定

リポジトリの Settings > Secrets and variables > Actions に以下を追加:

| Secret 名 | 内容 |
|---|---|
| `GEMINI_API_KEY` | Google Gemini API キー |
| `NOTION_API_KEY` | Notion Integration Token |
| `NOTION_DATABASE_ID` | 転記先 Notion データベース ID |

### 2. 動作確認

Actions タブ > "Newspick Daily" > "Run workflow" で手動実行できます。

## ローカル実行（テスト用）

```bash
# .env を設定してから実行
cp .env.example .env
# .env に各キーを記入

python scripts/newspick.py --now
```

## 運用メモ

- **検証・再試行**: ページ作成後に Notion を再取得して検証（ブロック数・Top Pick 見出し/トグル）。不合格は最大3回再試行し、最終失敗で `exit 1` → Actions ジョブ失敗（GitHub の失敗通知メール）。結果は `newspick_status.json`（artifact `newspick-status`）に保存。
- **Top Pick HTML**: `docs/newspick/YYYY-MM-DD.html` と `docs/index.html` を生成し、bot が自動コミット。Notion の「📊 本日のトレンド」直下（無い日はサマリー直下）に「📄 Top Pick HTML版」リンクを挿入。
- **画像の扱い**: 記事画像（og:image 等）は出典元の hotlink 表示のみで、保存・再配布しない。出典名を必ず併記。権利者の要請があれば `scripts/image_blocklist.txt` に該当ドメインを追記して再生成すると画像表示を外せる（`NEWSPICK_IMAGES=0` で全停止）。図解用 Gemini 呼び出しは既定OFF（`VISUAL_SPECS=1` でのみ有効）。
- **GitHub Pages 設定**: Settings > Pages > Source = "Deploy from a branch" / Branch = `main` / Folder = `/docs`。※公開リポジトリだと HTML が誰でも閲覧可能。
- **HTML_BASE_URL**: リンクのベース URL。既定 `https://sitonoy.github.io/Newspicks`。変更時は Settings > Secrets and variables > Actions > Variables に `HTML_BASE_URL` を登録。
- **keepalive**: 毎回 `gh workflow enable` を実行し、60日無活動による schedule 自動無効化を防止。さらに最終コミットが30日以上前なら空コミットを push。Actions が無効化された場合は Actions タブから手動で Enable。

構成・失敗時の自動対応の全体像は [ARCHITECTURE.md](ARCHITECTURE.md) を参照。
