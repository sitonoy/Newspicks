#!/usr/bin/env bash
# 使い方: upsert_issue.sh "<タイトル>" <classified.json>
# 環境変数: GH_TOKEN, REPO, RUN_URL, (任意) EXTRA_NOTE
# 同名の open な action-required Issue があればコメント追記、無ければ新規作成する。
set -euo pipefail

title="$1"
cls="$2"
body_file="$(mktemp)"

{
  echo "## 原因カテゴリ"
  echo "\`$(jq -r .category "$cls")\`"
  echo
  echo "## 証拠（マスク済）"
  echo '```'
  jq -r '.evidence[]' "$cls"
  echo '```'
  echo
  echo "## やること"
  jq -r .human_action "$cls"
  if [ -n "${EXTRA_NOTE:-}" ]; then
    echo
    echo "## 補足"
    printf '%s\n' "$EXTRA_NOTE"
  fi
  echo
  echo "## 該当 run"
  echo "${RUN_URL}"
} > "$body_file"

existing=$(gh issue list --repo "$REPO" --label action-required --state open --limit 100 --json number,title \
    | jq -r --arg t "$title" '.[] | select(.title == $t) | .number' | head -1)

if [ -n "$existing" ]; then
  gh issue comment "$existing" --repo "$REPO" --body-file "$body_file"
  echo "既存 Issue #$existing に追記"
else
  gh issue create --repo "$REPO" --title "$title" --label action-required --assignee sitonoy --body-file "$body_file"
fi
