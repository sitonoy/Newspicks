# ARCHITECTURE

Newspicks の構成説明（ブラックボックス解消用）。`docs/` は GitHub Pages で公開されるため、本ファイルはリポジトリ直下に置いている。

## ファイル一覧

| パス | 役割 | いつ動くか |
|---|---|---|
| `.github/workflows/newspick.yml` | 本体。ニュース収集→Notion転記→HTML生成→X下書き | 毎日 07:00 JST（cron）/ 手動 |
| `.github/workflows/newspick-heal.yml` | 失敗時の自動対応、成功時の Issue 自動クローズ | Newspick Daily 完了のたび |
| `scripts/newspick.py` | 収集・AI分析・Notion転記・検証・status JSON出力 | newspick.yml の collect ジョブ |
| `scripts/newspick_verify.py` | Notion クライアントと基本検証（Top Pick 見出し・件数。既存ページの再利用判定にも使用） | newspick.py から呼出 |
| `scripts/newspick_checks.py` | 作成物の✓検査（ページ項目・HTMLリンク/embed・X下書き）と結果出力 | newspick.py / x_draft_generator.py |
| `scripts/newspick_html.py` | Top Pick の HTML（1080×1080 の正方形スライド）と `docs/index.html` 生成、Notion へのリンク/embed 挿入 | newspick.py から呼出 |
| `scripts/newspick_images.py` | 各記事 URL に HTTP GET し og:image / twitter:image / image_src / 本文 img の順で画像 URL を取得（Google アラートのリダイレクトは実 URL に解決）。画像は保存せず URL のみ返す。失敗は None（orb フォールバック）。LLM 不使用 | newspick_html.py から呼出 |
| `scripts/image_blocklist.txt` | 画像表示を外すドメイン一覧（権利者要請時に追記） | newspick_images.py が参照 |
| `scripts/newspick_visual.py` | （既定OFF）Gemini 図解スペック。環境変数 `VISUAL_SPECS=1` のときだけ見出しの上書きに使用。newspick.yml では有効化していない | newspick_html.py から任意呼出 |
| `scripts/newspick_diagram.py` | インパクトメーター（SVG）。旧図解（before_after 等）は現行デッキでは未使用 | newspick_html.py から呼出 |
| `scripts/x_draft_generator.py` | 当日初出の記事1件から X 投稿下書きを作り、Notion の下書きを1つに置換 | newspick.yml の x_draft ジョブ |
| `scripts/heal/classify_failure.py` | 失敗ログのルールベース分類（秘密情報はマスク） | heal ワークフロー内 |
| `scripts/heal/upsert_issue.sh` | action-required Issue の作成/追記（重複防止） | heal ワークフロー内 |
| `scripts/heal/samples/*.log` | 分類器の動作確認用擬似ログ | 手動テスト時 |
| `docs/` | 公開 HTML（GitHub Pages、bot が自動コミット） | newspick.yml が更新 |
| `newspick_status.json` | 実行結果と検査一覧（artifact `newspick-status`、30日保持） | 実行ごとに生成 |
| `x_draft_status.json` | X下書きの結果と検査一覧（artifact `x-draft-status`） | 実行ごとに生成 |

## 画像の扱い（著作権・運用）

- 画像は出典元の **hotlink**（`<img src=元URL referrerpolicy="no-referrer">`）。リポジトリ・docs に保存・再配布しない。各画像に出典（媒体名）を必ず併記。
- 読み込めない場合は orb グラデーション＋記事アイコンにフォールバック。
- 権利者から要請があった場合: `scripts/image_blocklist.txt` に該当ドメインを1行追記 → HTML 再生成（または該当記事の `<img>` を削除）。`NEWSPICK_IMAGES=0` で画像取得を全停止できる。

## 1日の流れ

```
07:00 JST  Newspick Daily 起動
  collect:  収集(RSS/arXiv) -> Gemini分析 -> Notionページ作成 -> 検証(最大3回)
            -> 画像URL取得(HTTP GETのみ、失敗時はorbフォールバック) -> HTML生成(LLM追加呼出なし) -> docs/ を bot が commit&push -> status JSON を artifact 保存
  x_draft:  (collect の完了後。検査NGでもページがあれば実行) X下書きを作成し、旧下書きを置換
完了 -> Newspick Heal 起動
  成功: open な action-required Issue があれば「復旧しました」コメント+クローズ
  失敗: 下記「失敗時のサイクル」へ
```

## 内容の項目とスライド

- 日次分析（Gemini 1回）で High 記事に `factors` と `business_impact{affected, mechanism, japan, horizon}` を追加取得し、Notion トグル子要素（🔍 / 👥 / ⚙️ / 🇯🇵 / ⏱）に書く。出力上限は 65536 トークン。
- スライド: 表紙（画像なし）→ 記事（1面目: 画像・出来事・要因 / 2面目: 影響・ビジネス影響の表・打ち手）→ まとめ表。文は切り捨てず、700px 埋め込みで実効14px以上（設計上22px以上）。項目が無い旧ページはある項目だけで構成。

## X 投稿下書き

- 題材: 当日の記事から、過去3日のページと URL一致・見出し類似する話題と、見出しが未確定（検討・方針・〜か 等）の話題を除き、High と当日の報道媒体数で順位付けした上位5件をモデルに渡す（類似判定は文字 bigram による近似）。
- 文体: コンサルのリード文（出来事→日本への影響、「〜と考えられる/推察される」）。140字以内、ハッシュタグ0〜2。
- 冪等: 新下書きを追記 → 読み戻し検査に合格 → 旧下書きセクション（見出し・本文・参考資料の形に一致するブロックのみ）を削除。失敗時は旧下書きが残る。

## ✓検査と修正ループ（最大3回）

| 対象 | 検査 | NG時 |
|---|---|---|
| 新規ページ | 必須見出し、High トグルの要約・インパクト・リンク・追加5項目 | 理由をモデルに渡して再生成。最終NGでもページは残す |
| 再利用ページ | 追加5項目を除く同上 | 再生成しない |
| HTML | 生成成功、リンク1つ、embed1つ（https 公開時） | 重複削除・再挿入（LLM不使用） |
| X下書き | 140字、禁止表現、ハッシュタグ、絵文字、必須構成、参考資料リンク、セクション1つ | 理由を渡して再生成 |

結果はログ・status JSON・`$GITHUB_STEP_SUMMARY` に ✓/✗ で出力。最終NGは非ゼロ終了し、ログの `FINAL_CHECK_FAILED` を heal が `verify_failed` に分類する。LLM 呼び出しは通常時、日次で分析1回＋下書き1回。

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
