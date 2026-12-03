#!/usr/bin/env python3
"""
X 投稿下書き生成スクリプト
────────────────────────────────────
本日の Notion AI ニュースページから「過去数日に出ていない最もホットな記事」を1件選び、
Gemini でコンサルのリード文調の X 投稿文を作って Notion ページ末尾に下書きを置く。
冪等: 新しい下書きを追記して読み戻し検査に合格してから、既存の下書きセクションを除去する。
NG は理由をモデルに渡して再生成（最大3回）。最終NGは非ゼロ終了。

起動: python scripts/x_draft_generator.py
────────────────────────────────────
"""

import datetime
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

# ── パス ──────────────────────────────────────────────────────────
SCRIPT_DIR = Path(__file__).parent
ENV_FILE   = Path.home() / ".config" / "newspick" / ".env"
LOG_FILE   = SCRIPT_DIR / "x_draft.log"

sys.path.insert(0, str(SCRIPT_DIR))
import newspick_checks as checks
from newspick_html import _parse_article
from newspick_images import resolve_url
from newspick_verify import NotionClient, plain

# ── .env 読み込み ─────────────────────────────────────────────────
def _load_env(path: Path) -> None:
    if not path.exists():
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))

_load_env(ENV_FILE)

# ── 設定 ──────────────────────────────────────────────────────────
GEMINI_API_KEY     = os.environ.get("GEMINI_API_KEY", "").strip()
NOTION_API_KEY     = os.environ.get("NOTION_API_KEY", "")
NOTION_DATABASE_ID = os.environ.get("NOTION_DATABASE_ID", "")
NOTION_VERSION     = "2022-06-28"
GEMINI_MODEL       = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
_GEMINI_BASE       = "https://generativelanguage.googleapis.com/v1beta/models"

_JST = datetime.timezone(datetime.timedelta(hours=9))

HEADING        = "📝 X投稿下書き"
REF_HEADING    = "参考資料"
MAX_ATTEMPTS   = 3
PAST_DAYS      = 3    # 既出判定でさかのぼる日数
CANDIDATES     = 5    # モデルに渡す候補数
STATUS_FILE    = Path(os.environ.get("X_DRAFT_STATUS_FILE", str(SCRIPT_DIR.parent / "x_draft_status.json")))

# ── ロギング ──────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("x_draft")

# ── Notion 読み取り ───────────────────────────────────────────────
def _page_title(date: datetime.date) -> str:
    return f"{date.strftime('%Y年%m月%d日')} AI ニュース"


def _find_page(nc: NotionClient, date: datetime.date) -> str | None:
    res = nc.request("POST", f"databases/{NOTION_DATABASE_ID}/query", {
        "filter": {"property": "名前", "title": {"equals": _page_title(date)}},
        "sorts": [{"timestamp": "created_time", "direction": "descending"}],
        "page_size": 1,
    })
    pages = res.get("results", [])
    return pages[0]["id"] if pages else None


def _page_articles(nc: NotionClient, blocks: list[dict]) -> list[dict]:
    """ページ内の全記事トグル（High / Medium / Low）を項目別に読む"""
    out = []
    for b in blocks:
        if b.get("type") != "toggle":
            continue
        time.sleep(0.35)  # Notion rate limit (3 req/s)
        a = _parse_article(nc, b)
        if not a["level"]:
            head = plain(b)
            a["level"] = "High" if head.startswith("🔴") else "Medium" if head.startswith("🟡") else "Low"
        if a["url"]:
            out.append(a)
    return out


def _past_articles(nc: NotionClient, today: datetime.date) -> list[dict]:
    past: list[dict] = []
    for d in range(1, PAST_DAYS + 1):
        try:
            pid = _find_page(nc, today - datetime.timedelta(days=d))
            if pid:
                past += _page_articles(nc, nc.children(pid))
        except Exception as e:  # noqa: BLE001  既出照合の欠落は致命ではない
            log.warning(f"過去ページの取得失敗（{d}日前）: {e}")
    log.info(f"既出照合: 過去{PAST_DAYS}日の記事 {len(past)} 件")
    return past


# ── 題材の選定（LLM 不使用） ──────────────────────────────────────
_UNSETTLED = re.compile(r"検討|方針|可能性|観測|見通し|協議|模索|草案|噂|との報道|か$|か。")


def _norm_url(url: str) -> str:
    p = urlsplit(resolve_url(url))
    return (p.netloc.lower().removeprefix("www.") + p.path).rstrip("/")


def _grams(title: str) -> set[str]:
    t = re.sub(r"\s+[-－–|｜]\s+[^-－–|｜]{2,24}$", "", title)  # 末尾の媒体名
    t = re.sub(r"[\W_]+", "", t.lower())
    return {t[i:i + 2] for i in range(len(t) - 1)}


def _similarity(a: str, b: str) -> float:
    x, y = _grams(a), _grams(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def select_candidates(today: list[dict], past: list[dict]) -> list[dict]:
    """既出（URL一致・見出し類似）と未確定の話題を除き、当日の報道媒体数と High を加味して上位を返す"""
    past_urls = {_norm_url(a["url"]) for a in past}

    def seen(a):
        return _norm_url(a["url"]) in past_urls or any(_similarity(a["title"], p["title"]) >= 0.4 for p in past)

    def score(a):
        sources = {b["source"] for b in today if b is not a and _similarity(a["title"], b["title"]) >= 0.3}
        sources.discard(a["source"])
        return {"High": 3, "Medium": 1}.get(a["level"], 0) + 2 * len(sources)

    fresh = [a for a in today if not seen(a)]
    if not fresh:
        log.warning("当日初出の記事が無いため、既出を含めて選定")
        fresh = today
    settled = [a for a in fresh if not _UNSETTLED.search(a["title"])] or fresh
    picked: list[dict] = []
    for a in sorted(settled, key=score, reverse=True):  # 同一話題は1件にまとめる
        if all(_similarity(a["title"], b["title"]) < 0.4 for b in picked):
            picked.append(a)
    log.info(f"題材候補: 当日{len(today)}件 → 初出{len(fresh)}件 → 確定情報{len(settled)}件")
    return picked[:CANDIDATES]


# ── 生成 ──────────────────────────────────────────────────────────
_DRAFT_PROMPT = """\
あなたは戦略コンサルタントです。下の候補記事から1件を選び、コンサルレポートのリード文の文体で X 投稿文を1つ書きます。

## 記事の選び方
- 候補は「当日初出・話題性」の順。原則として番号の小さいものを選ぶ。
- 次に当たる記事は飛ばす: 「過去数日の話題」と同じ出来事 / 規制や計画の詳細が未確定・「検討中」の段階。

## 構成（2〜3文、「。」で区切る）
1. 対象記事の出来事を簡潔に説明する
2. それが日本（日本企業・国内市場）に及ぼす影響を、どの業界・機能に何が起きるかまで端的に書く

## 文体
- 常体。最後の文は「〜と考えられる」「〜と推察される」「〜とみられる」「〜と見込まれる」のいずれかで終える
- 使用禁止: 「です」「ます」「でしょう」「じゃないかな」「だな」「かもね」「注目される」「重要となる」「求められている」「加速」「再構築」「変革」「……」「…」
- 絵文字は使わない
- 全体で140字以内（ハッシュタグ込み）。目標は100〜130字。ハッシュタグは0〜2個
- 記事に書かれていない数値・固有名詞を作らない

## 形式例（A社・B機能などは形式を示す仮置き。内容は真似せず、仮置き語を出力しない）
良い例: 「A社がB機能の提供を開始した。国内のC業界では、D業務の外注を前提とした料金体系が見直しを迫られると考えられる。」
悪い例: 「A社の新機能が注目されるね。日本でも変革が加速するんじゃないかな😊🚀 #AI #DX #生成AI」（口語、抽象語、絵文字、影響の中身が無い）

## 過去数日の話題（同じ出来事は選ばない）
{past}

## 候補記事
{candidates}

## 出力（JSONのみ）
{"article_id": 選んだ記事の番号, "post": "投稿文"}
"""


def _build_prompt(candidates: list[dict], past: list[dict], feedback: str = "") -> str:
    items = [{"id": i, "title": a["title"], "source": a["source"], "impact": a["level"],
              "summary": a["summary"], "impact_reason": a["impact"],
              **{k: a[k] for k in checks.EXTRA_FIELDS if a.get(k)}}
             for i, a in enumerate(candidates, 1)]
    past_titles = [a["title"] for a in past if a["level"] == "High"][:30]
    prompt = (_DRAFT_PROMPT
              .replace("{past}", "\n".join(f"- {t}" for t in past_titles) or "（なし）")
              .replace("{candidates}", json.dumps(items, ensure_ascii=False, indent=1)))
    if feedback:
        prompt += f"\n## 直前の案は検査で不合格。次の指摘を必ず解消して書き直すこと\n{feedback}\n"
    return prompt


def generate_x_draft(prompt: str) -> dict:
    """Gemini を1回呼んで {"article_id", "post"} を返す（通信/JSON エラーのみ再試行）"""
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.5,
            "maxOutputTokens": 600,
            "responseMimeType": "application/json",
            "thinkingConfig": {"thinkingLevel": "minimal"},
        },
    }).encode()
    req = Request(f"{_GEMINI_BASE}/{GEMINI_MODEL}:generateContent", data=body, method="POST", headers={
        "Content-Type": "application/json",
        "x-goog-api-key": GEMINI_API_KEY,
    })
    for attempt in range(3):
        try:
            with urlopen(req, timeout=60) as r:
                resp = json.loads(r.read())
            raw = resp["candidates"][0]["content"]["parts"][0]["text"].strip()
            if "```" in raw:
                raw = raw.split("```")[1].strip().removeprefix("json").strip()
            parsed = json.loads(raw)
            return {"post": str(parsed.get("post", "")).strip(), "article_id": parsed.get("article_id")}
        except Exception as e:  # noqa: BLE001
            if attempt < 2:
                log.warning(f"AI API リトライ {attempt+1}/3: {e}")
                time.sleep(15)
            else:
                log.error(f"AI API 失敗: {e}")
                raise


# ── Notion への書き戻し ───────────────────────────────────────────
def _block(kind: str, text: str, url: str = "") -> dict:
    rt = {"type": "text", "text": {"content": text[:2000], **({"link": {"url": url}} if url else {})}}
    return {"object": "block", "type": kind, kind: {"rich_text": [rt]}}


def _draft_blocks(post: str, article: dict) -> list[dict]:
    divider = {"object": "block", "type": "divider", "divider": {}}
    return [divider, _block("heading_1", HEADING), _block("paragraph", post),
            divider, _block("heading_3", REF_HEADING),
            _block("paragraph", article["title"], article["url"])]


def _links(block: dict) -> list[str]:
    rich = block.get(block.get("type", ""), {}).get("rich_text", [])
    return [u for t in rich if (u := t.get("href") or (t.get("text", {}).get("link") or {}).get("url"))]


def find_sections(blocks: list[dict]) -> list[list[dict]]:
    """このスクリプトが生成した下書きセクションだけを切り出す。

    形: [divider] / 見出し / 本文段落 / [divider / 参考資料 / リンク段落…]。
    この形に合わないブロック（Top Pick の HTML リンク・embed・他の本文）は含めない。
    """
    def at(i, kind):
        return 0 <= i < len(blocks) and blocks[i]["type"] == kind

    sections, used = [], set()
    for i, b in enumerate(blocks):
        if not (b["type"] == "heading_1" and plain(b).strip() == HEADING):
            continue
        idx = [i - 1] if at(i - 1, "divider") and i - 1 not in used else []
        idx.append(i)
        j = i + 1
        if at(j, "paragraph") and not checks.is_html_link(blocks[j]):
            idx.append(j)
            j += 1
        if at(j, "divider") and at(j + 1, "heading_3") and plain(blocks[j + 1]).strip() == REF_HEADING:
            idx += [j, j + 1]
            j += 2
            while at(j, "paragraph") and _links(blocks[j]) and not checks.is_html_link(blocks[j]):
                idx.append(j)
                j += 1
        used.update(idx)
        sections.append([blocks[k] for k in idx])
    return sections


def check_section(section: list[dict], url: str) -> list:
    kinds = [b["type"] for b in section if b["type"] != "divider"]
    post = next((plain(b) for b in section if b["type"] == "paragraph" and not _links(b)), "")
    links = [u for b in section if b["type"] == "paragraph" for u in _links(b)]
    return checks.check_post(post) + [
        ("参考資料リンクあり", "heading_3" in kinds and links == [url], f"リンク {len(links)} 件"),
    ]


def _delete(nc: NotionClient, section: list[dict]) -> None:
    for b in reversed(section):  # 末尾から消す（途中失敗でも残りはセクションとして再検出できる）
        nc.request("DELETE", f"blocks/{b['id']}")


def _remove_others(nc: NotionClient, page_id: str, keep: set[str]) -> list[list[dict]]:
    """keep 以外の下書きセクションを除去し、残ったセクション一覧を読み戻して返す（最大3回）"""
    for n in range(1, MAX_ATTEMPTS + 1):
        try:
            old = [s for s in find_sections(nc.children(page_id)) if not keep & {b["id"] for b in s}]
            if not old:
                break
            log.info(f"旧下書きセクションを除去: {len(old)} 件")
            for s in old:
                _delete(nc, s)
        except Exception as e:  # noqa: BLE001
            log.warning(f"旧下書きの除去に失敗 {n}/{MAX_ATTEMPTS}: {e}")
            time.sleep(2 * n)
    return find_sections(nc.children(page_id))


def create_draft(nc: NotionClient, page_id: str, candidates: list[dict], past: list[dict]) -> tuple[bool, list, int]:
    """生成 → 事前検査 → 追記 → 読み戻し検査 → 旧除去。戻り値 (成功, 検査結果, 試行回数)"""
    feedback, result = "", []
    for n in range(1, MAX_ATTEMPTS + 1):
        out = generate_x_draft(_build_prompt(candidates, past, feedback))
        post = out["post"]
        log.info(f"投稿文（{n}回目, {len(post)}字）:\n{post}")
        try:
            idx = int(out["article_id"]) - 1
        except (TypeError, ValueError):
            idx = -1
        result = checks.check_post(post)
        if not 0 <= idx < len(candidates):
            result.append(("題材の番号", False, f"候補にない article_id: {out['article_id']}"))
        if checks.passed(result):
            article = candidates[idx]
            res = nc.request("PATCH", f"blocks/{page_id}/children",
                             {"children": _draft_blocks(post, article)})
            new_ids = {b["id"] for b in res.get("results", [])}
            new = next((s for s in find_sections(nc.children(page_id))
                        if new_ids & {b["id"] for b in s}), [])
            result = check_section(new, article["url"])
            if checks.passed(result):
                left = _remove_others(nc, page_id, new_ids)
                result.append(("下書きセクションが1つだけ", len(left) == 1, f"{len(left)} 個"))
                return checks.passed(result), result, n
            if new:
                _delete(nc, new)  # 不合格の新セクションは撤去（旧は残る）
        feedback = checks.ng_reasons(result) + f"\n直前の案: {post}"
        log.warning(f"下書き検査NG {n}/{MAX_ATTEMPTS}: {checks.ng_reasons(result)}")
    return False, result, MAX_ATTEMPTS


# ── メイン ────────────────────────────────────────────────────────
def _write_status(status: dict) -> None:
    try:
        STATUS_FILE.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as e:
        log.warning(f"status JSON 書き込み失敗: {e}")


def run(nc: NotionClient, today: datetime.date) -> bool:
    status = {"date": today.isoformat(), "result": "failure", "reason": "unknown"}
    try:
        page_id = _find_page(nc, today)
        if not page_id:
            status["reason"] = f"本日のページが見つかりません: {_page_title(today)}"
            log.error(status["reason"])
            return False
        articles = _page_articles(nc, nc.children(page_id))
        if not articles:
            status["reason"] = "本日のページに記事がありません"
            log.error(status["reason"])
            return False
        past = _past_articles(nc, today)
        ok, result, attempts = create_draft(nc, page_id, select_candidates(articles, past), past)
        status["attempts"] = attempts
        status["checks"] = checks.report("X投稿下書き検査", result, log)
        if ok:
            status.update(result="success", reason="ok")
        else:
            status["reason"] = f"{checks.FINAL_NG_MARK}: {checks.ng_reasons(result)}"
            log.error(f"{checks.FINAL_NG_MARK} X下書き 検証不合格: {checks.ng_reasons(result)}")
        return ok
    except Exception as e:  # noqa: BLE001
        log.exception("X 下書き生成で例外")
        status["reason"] = f"exception: {e}"
        return False
    finally:
        _write_status(status)


def main() -> None:
    missing = [k for k, v in {
        "GEMINI_API_KEY":     GEMINI_API_KEY,
        "NOTION_API_KEY":     NOTION_API_KEY,
        "NOTION_DATABASE_ID": NOTION_DATABASE_ID,
    }.items() if not v]
    if missing:
        log.error(f"未設定の必須項目: {', '.join(missing)}")
        sys.exit(1)

    log.info("━━━ X 下書き生成 開始 ━━━")
    ok = run(NotionClient(NOTION_API_KEY, NOTION_VERSION), datetime.datetime.now(_JST).date())
    log.info("━━━ X 下書き生成 完了 ━━━" if ok else "━━━ X 下書き生成 失敗 ━━━")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
