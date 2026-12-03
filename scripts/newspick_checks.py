"""作成物の✓検査と結果出力（標準ライブラリのみ・LLM 呼び出しなし）

検査結果は (名前, 合否, NG理由) のタプルのリスト。report() でログ / status JSON 用 / $GITHUB_STEP_SUMMARY に出力する。
"""
import os
import re

from newspick_verify import TOP_PICK_KEY, NotionClient, plain, top_pick_toggles

LINK_LABEL = "📄 Top Pick HTML版"
# 検査の最終NGを示すマーカー（scripts/heal/classify_failure.py が verify_failed に分類する）
FINAL_NG_MARK = "FINAL_CHECK_FAILED"

# High 記事トグルの追加項目: analysis のキー → (絵文字, ラベル)
EXTRA_FIELDS = {
    "factors":   ("🔍", "要因"),
    "affected":  ("👥", "影響を受ける業界・機能"),
    "mechanism": ("⚙️", "変化のメカニズム"),
    "japan":     ("🇯🇵", "日本企業への影響"),
    "horizon":   ("⏱", "時間軸"),
}
REQUIRED_HEADINGS = (TOP_PICK_KEY, "注目記事", "参考情報")

Check = tuple[str, bool, str]


def passed(checks: list[Check]) -> bool:
    return all(ok for _, ok, _ in checks)


def ng_reasons(checks: list[Check]) -> str:
    return " / ".join(f"{name}: {why}" for name, ok, why in checks if not ok)


def report(title: str, checks: list[Check], log) -> list[dict]:
    """✓/✗ 一覧をログと $GITHUB_STEP_SUMMARY に出し、status JSON 用の list を返す"""
    lines = [f"{'✓' if ok else '✗'} {name}" + ("" if ok else f" — {why}") for name, ok, why in checks]
    log.info("検査結果（%s）:\n  %s", title, "\n  ".join(lines))
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"### {title}\n\n" + "".join(f"- {x}\n" for x in lines) + "\n")
        except OSError as e:
            log.warning("STEP_SUMMARY 書き込み失敗: %s", e)
    return [{"name": n, "ok": ok, "reason": "" if ok else why} for n, ok, why in checks]


# ── Newspick ページ ─────────────────────────────────────────────
def check_page_content(nc: NotionClient, blocks: list[dict], strict: bool) -> list[Check]:
    """必須見出しと Top Pick トグルの項目。strict=False（再利用する既存/旧形式ページ）は追加項目を要求しない"""
    heads = [plain(b) for b in blocks if b["type"] == "heading_1"]
    missing = [k for k in REQUIRED_HEADINGS if not any(k in h for h in heads)]
    checks: list[Check] = [("必須見出し", not missing, "見出しなし: " + "、".join(missing))]
    toggles = top_pick_toggles(blocks)
    if not toggles:
        return checks + [("Top Pick トグル", False, "Top Pick 記事なし")]
    problems = []
    for tg in toggles:
        texts = [plain(c).strip() for c in nc.children(tg["id"]) if c.get("type") == "paragraph"]
        need = {"📝": "要約", "📊": "インパクト", "🔗": "記事リンク"}
        lack = [label for mark, label in need.items()
                if not any(t.startswith(mark) and (mark == "🔗" or re.sub(r"^.*?[:：]|^📝", "", t).strip())
                           for t in texts)]
        if strict:
            for mark, label in EXTRA_FIELDS.values():
                head = f"{mark} {label}:"
                if not any(t.startswith(head) and t[len(head):].strip() for t in texts):
                    lack.append(label)
        if lack:
            problems.append(f"「{plain(tg)[:30]}」に {'・'.join(lack)} がない")
    return checks + [("Top Pick トグルの項目", not problems, " / ".join(problems[:6]))]


def is_html_link(b: dict) -> bool:
    return b.get("type") == "paragraph" and plain(b).startswith(LINK_LABEL)


def is_html_embed(b: dict) -> bool:
    return b.get("type") == "embed" and "/newspick/" in (b.get("embed", {}).get("url") or "")


def check_page_html(blocks: list[dict], need_embed: bool) -> list[Check]:
    n_link = sum(map(is_html_link, blocks))
    checks: list[Check] = [("HTMLリンクが1つ", n_link == 1, f"{n_link} 個")]
    if need_embed:
        n = sum(map(is_html_embed, blocks))
        checks.append(("HTML embedが1つ", n == 1, f"{n} 個"))
    return checks


# ── X 投稿下書き ───────────────────────────────────────────────
MAX_POST_LEN = 140
_BANNED = ["じゃないかな", "かもね", "です", "ます", "でしょう", "注目される", "注目され", "注目を集め",
           "重要となる", "重要となり", "重要になる", "求められ", "加速", "再構築", "変革", "……", "…"]
_BANNED_RE = [(r"だな(?=[。、！!？?\s#」』)）]|$)", "だな"), (r"[ABCD](社|機能|業界|業務)(?![A-Za-z])", "形式例の仮置き語")]
_ENDING = re.compile(r"(と考えられる|と考えられよう|と推察される|と推察できる|とみられる|と見られる|と見込まれる)$")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿]")
_TAG = re.compile(r"[#＃][^\s#＃]+")


def check_post(post: str) -> list[Check]:
    """投稿文そのものの検査（Notion 書き込み前の事前検査と、読み戻し後の検査の両方で使う）"""
    body = _TAG.sub("", post).strip()
    sents = [s.strip() for s in re.split(r"[。\n]+", body) if s.strip()]
    banned = [w for w in _BANNED if w in post] + [label for rx, label in _BANNED_RE if re.search(rx, post)]
    tags, emojis = len(_TAG.findall(post)), len(_EMOJI.findall(post))
    structure = []
    if len(sents) < 2:
        structure.append("「記事の説明」と「日本への影響」の2文以上になっていない")
    if not any("日本" in s or "国内" in s for s in sents):
        structure.append("日本への影響の記述がない")
    if not sents or not _ENDING.search(sents[-1]):
        structure.append("最後の文が「〜と考えられる」「〜と推察される」等で終わっていない")
    return [
        ("140字以内", 0 < len(post) <= MAX_POST_LEN, f"{len(post)} 字"),
        ("禁止表現なし", not banned, "禁止表現: " + "、".join(dict.fromkeys(banned))),
        ("ハッシュタグ0〜2個", tags <= 2, f"{tags} 個"),
        ("絵文字は1個以内", emojis <= 1, f"{emojis} 個"),
        ("必須構成（説明→日本への影響）", not structure, "、".join(structure)),
    ]
