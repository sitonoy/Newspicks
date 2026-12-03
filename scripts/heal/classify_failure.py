#!/usr/bin/env python3
"""Newspick Daily 失敗ログのルールベース分類器（標準ライブラリのみ）。

使い方:
    python scripts/heal/classify_failure.py LOG_FILE [--status newspick_status.json]
出力: JSON {category, auto_fixable, human_action, evidence}
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = "sitonoy/Newspicks"


# ── マスク ─────────────────────────────────────────────
_KV = re.compile(r"(?i)(api[_-]?key|token|secret|authorization)(\s*[=:]\s*)([^\s,'\"&]{6,})")
_QKEY = re.compile(r"(?i)([?&]key=)[^\s&'\"]+")
_OTHERS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"(?:secret|ntn|sk-ant|sk|ghp|gho|ghs|github_pat)_[0-9A-Za-z_\-]{16,}"),
    re.compile(r"Bearer\s+[0-9A-Za-z_\-\.=]{12,}", re.I),
    re.compile(r"\b[0-9a-f]{32}\b"),
]


def mask(text: str) -> str:
    text = _KV.sub(lambda m: f"{m.group(1)}{m.group(2)}***", text)
    text = _QKEY.sub(lambda m: f"{m.group(1)}***", text)
    for p in _OTHERS:
        text = p.sub("***", text)
    return text


# ── 人間向け手順 ───────────────────────────────────────
HUMAN = {
    "transient": "一時的な障害の可能性が高いです。自動で1回だけ再実行します。再実行も失敗した場合は Actions タブで状況を確認してください。",
    "notion_auth": (
        "Notion の認証/共有が失効しています。\n"
        "1. https://www.notion.so/profile/integrations で該当 Integration の Internal Integration Secret を確認（必要なら再発行）\n"
        "2. 転記先データベースを開き「...」>「接続」で当該 Integration が共有されているか確認（解除されていれば再追加）\n"
        f"3. `gh secret set NOTION_API_KEY --repo {REPO}` で更新（または Settings > Secrets and variables > Actions）\n"
        "4. DB を作り直した場合は `NOTION_DATABASE_ID` も更新\n"
        f"5. `gh workflow run newspick.yml --repo {REPO}` で再実行"
    ),
    "notion_schema": (
        "Notion DB のプロパティ構成が想定と異なります（400 validation）。\n"
        "1. 転記先DBのプロパティ名・型（タイトル等）を変更していないか確認し、元に戻す\n"
        "2. 意図した変更なら scripts/newspick.py の該当プロパティ名を修正\n"
        f"3. `gh workflow run newspick.yml --repo {REPO}` で再実行"
    ),
    "gemini_auth": (
        "Gemini API キーが無効です。\n"
        "1. https://aistudio.google.com/apikey でキーを再発行\n"
        f"2. `gh secret set GEMINI_API_KEY --repo {REPO}` で更新（または Settings > Secrets and variables > Actions）\n"
        f"3. `gh workflow run newspick.yml --repo {REPO}` で再実行"
    ),
    "gemini_quota": (
        "Gemini API の無料枠/クォータが枯渇しています。\n"
        "1. https://aistudio.google.com/ の Usage で使用状況を確認\n"
        "2. 日次枠のリセット（太平洋時間0時）を待つ、または課金有効化/別プロジェクトのキーに切替\n"
        f"3. キーを替えた場合は `gh secret set GEMINI_API_KEY --repo {REPO}`\n"
        f"4. `gh workflow run newspick.yml --repo {REPO}` で再実行"
    ),
    "gemini_model": (
        "Gemini のモデル名が廃止/未提供の可能性があります。コード修正（モデル名の更新）が必要です。\n"
        "自動修正が設定済みなら PR が作成されます。未設定の場合は scripts/newspick.py のモデル名を\n"
        "https://ai.google.dev/gemini-api/docs/models の現行名に更新してください。"
    ),
    "code_error": (
        "リポジトリ内コードの例外です。自動修正が設定済みなら PR が作成されます。\n"
        "未設定の場合は Traceback を元に scripts/ 配下を修正してください。"
    ),
    "verify_failed": (
        "作成物の検査に最終不合格でした（Notion ページの項目/HTMLリンク/embed、または X投稿下書き）。\n"
        "自動修正が設定済みなら PR が作成されます。未設定の場合は newspick_status.json の reason と\n"
        "scripts/newspick_checks.py / newspick_verify.py を確認し、プロンプト/検査条件を見直してください。"
    ),
    "unknown": (
        "原因を自動特定できませんでした。\n"
        "1. 該当 run のログを開いて失敗ステップを確認\n"
        "2. 外部サービス障害でなければ scripts/ のコードを確認\n"
        f"3. 解消後 `gh workflow run newspick.yml --repo {REPO}` で再実行"
    ),
}
AUTO_FIXABLE = {"transient": True, "code_error": True, "gemini_model": True, "verify_failed": True}

NOTION_RE = re.compile(r"notion", re.I)
GEMINI_RE = re.compile(r"gemini|generativelanguage|googleapis|AI API", re.I)
CODE_EXC = re.compile(
    r"\b(NameError|TypeError|AttributeError|KeyError|IndexError|ValueError|SyntaxError|IndentationError|"
    r"ImportError|ModuleNotFoundError|UnboundLocalError|ZeroDivisionError|AssertionError)\b"
)


def _lines_with(lines, pattern, service=None):
    rx = re.compile(pattern, re.I)
    return [ln for ln in lines if rx.search(ln) and (service is None or service.search(ln))]


def _last_traceback(lines):
    idx = [i for i, ln in enumerate(lines) if "Traceback (most recent call last)" in ln]
    return lines[idx[-1]:idx[-1] + 40] if idx else []


def classify(log: str, status: dict | None = None) -> dict:
    lines = log.splitlines()
    if status:
        lines = lines + [f"[status.reason] {status.get('reason', '')}"]

    def result(cat, ev):
        ev = [mask(x.strip())[:300] for x in ev if x.strip()][:8]
        return {"category": cat, "auto_fixable": AUTO_FIXABLE.get(cat, False),
                "human_action": HUMAN[cat], "evidence": ev}

    # 1) Gemini クォータ
    ev = _lines_with(lines, r"RESOURCE_EXHAUSTED|exceeded your current quota|quota")
    ev = [x for x in ev if not NOTION_RE.search(x) or GEMINI_RE.search(x)]
    if ev:
        return result("gemini_quota", ev)

    # 2) Gemini モデル
    ev = _lines_with(
        lines,
        r"models/[\w\.\-]+ is not found|model.{0,60}(not found|deprecated|no longer)|"
        r"\b404\b.{0,200}models/|models/.{0,200}\b404\b",
    )
    if ev:
        return result("gemini_model", ev)

    # 3) Gemini 認証
    ev = _lines_with(lines, r"API key (not valid|invalid|expired)|API_KEY_INVALID|PERMISSION_DENIED|UNAUTHENTICATED")
    if not ev:
        ev = [x for x in _lines_with(lines, r"\b(401|403)\b|unauthorized|forbidden", GEMINI_RE)
              if not NOTION_RE.search(x)]
    if ev:
        return result("gemini_auth", ev)

    # 4) Notion 認証・共有
    ev = _lines_with(lines, r"object_not_found|restricted_resource|\"unauthorized\"|API token is invalid|"
                            r"\b(401|403)\b.*notion|notion.*\b(401|403)\b|Unauthorized for url")
    if ev:
        return result("notion_auth", ev)

    # 5) Notion スキーマ
    ev = _lines_with(lines, r"validation_error|body failed validation|is not a property that exists|"
                            r"\b400\b.*notion|notion.*\b400\b")
    if ev:
        return result("notion_schema", ev)

    # 5.5) 作成物の検査が最終NG（ログ中の一時障害の痕跡より優先）
    ev = _lines_with(lines, r"FINAL_CHECK_FAILED")
    if ev:
        return result("verify_failed", ev)

    tb = _last_traceback(lines)
    own_tb = any(re.search(r"scripts[/\\]", ln) for ln in tb)
    code_exc = bool(CODE_EXC.search("\n".join(tb)))

    # 6) 一時的障害（自コードの例外が決定的でない場合のみ）
    ev = _lines_with(
        lines,
        r"timed? ?out|timeout|\b50[0234]\b|Service Unavailable|Bad Gateway|Gateway Time-?out|"
        r"\b429\b|rate.?limit|Connection (reset|aborted|refused|error)|RemoteDisconnected|"
        r"Temporary failure|Name or service not known|ConnectionError|URLError|EOF occurred|"
        r"internal_server_error|service_unavailable",
    )
    if ev and not (own_tb and code_exc):
        return result("transient", ev)

    # 7) 自リポジトリのコード例外
    if own_tb and code_exc:
        return result("code_error", tb[-8:])

    # 8) 検証失敗
    ev = _lines_with(lines, r"検証不合格|検証.*3回|verify.*fail|attempt 3:|再試行上限")
    if ev:
        return result("verify_failed", ev)

    return result("unknown", [x for x in lines if re.search(r"error|failed|exception|exit code", x, re.I)][-6:])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("log_file")
    ap.add_argument("--status", default=None)
    ap.add_argument("--mask", action="store_true", help="分類せず、マスク済みログ全文を出力")
    a = ap.parse_args()
    p = Path(a.log_file)
    log = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
    if a.mask:
        sys.stdout.write(mask(log))
        return 0
    status = None
    if a.status and Path(a.status).exists():
        try:
            status = json.loads(Path(a.status).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            status = None
    json.dump(classify(log, status), sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
