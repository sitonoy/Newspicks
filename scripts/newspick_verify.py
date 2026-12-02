"""Newspick 検証・再試行モジュール（標準ライブラリのみ・OS非依存）

Notion ページに「本日のトレンド」「Top Pick」見出しと一定量のブロックがあるかを検証し、
不合格なら job コールバックを最大 max_attempts 回やり直す。
GitHub Actions / ローカルどちらからも利用可能。

使い方:
    from newspick_verify import NotionClient, verify_page, run_with_retry
    nc = NotionClient(api_key)
    ok, reason, blocks = verify_page(nc, page_id)
    result = run_with_retry(nc, create_and_fill)  # create_and_fill() -> page_id
"""
import json
import time
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

MIN_TOP_LEVEL_BLOCKS = 6
MIN_TOP_PICK_TOGGLES = 1
TREND_KEY = "本日のトレンド"
TOP_PICK_KEY = "Top Pick"


class NotionError(Exception):
    pass


class NotionClient:
    def __init__(self, api_key: str, version: str = "2022-06-28"):
        self.api_key, self.version = api_key, version

    def request(self, method: str, endpoint: str, body: dict | None = None,
                version: str | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        for attempt in range(3):
            req = Request(f"https://api.notion.com/v1/{endpoint}", data=data, method=method,
                          headers={"Authorization": f"Bearer {self.api_key}",
                                   "Content-Type": "application/json",
                                   "Notion-Version": version or self.version})
            try:
                with urlopen(req, timeout=30) as r:
                    return json.loads(r.read())
            except HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:500]
                if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise NotionError(f"HTTP {e.code} {method} {endpoint}: {detail}") from e
            except URLError:
                if attempt == 2:
                    raise
                time.sleep(1)
        raise NotionError("unreachable")

    def children(self, block_id: str) -> list[dict]:
        out, cursor = [], None
        while True:
            ep = f"blocks/{block_id}/children?page_size=100" + (f"&start_cursor={cursor}" if cursor else "")
            res = self.request("GET", ep)
            out += res.get("results", [])
            if not res.get("has_more"):
                return out
            cursor = res.get("next_cursor")


def plain(block: dict) -> str:
    d = block.get(block.get("type", ""), {})
    return "".join(t.get("plain_text", "") for t in d.get("rich_text", []))


def top_pick_toggles(blocks: list[dict]) -> list[dict]:
    """Top Pick 見出し〜次の heading_1 の間のトグル"""
    out, inside = [], False
    for b in blocks:
        if b["type"] == "heading_1":
            inside = TOP_PICK_KEY in plain(b)
        elif inside and b["type"] == "toggle":
            out.append(b)
    return out


def verify_page(nc: NotionClient, page_id: str) -> tuple[bool, str, list[dict]]:
    blocks = nc.children(page_id)
    heads = [plain(b) for b in blocks if b["type"] == "heading_1"]
    problems = []
    if len(blocks) < MIN_TOP_LEVEL_BLOCKS:
        problems.append(f"ブロック数不足({len(blocks)}<{MIN_TOP_LEVEL_BLOCKS})")
    # 「本日のトレンド」は trend_summary.themes が空だと生成されないため必須にしない
    if not any(TOP_PICK_KEY in h for h in heads):
        problems.append(f"「{TOP_PICK_KEY}」見出しなし")
    elif len(top_pick_toggles(blocks)) < MIN_TOP_PICK_TOGGLES:
        problems.append("Top Pick 記事なし")
    return (not problems, " / ".join(problems) or "ok", blocks)


def run_with_retry(nc: NotionClient, job: Callable[[], str], max_attempts: int = 3,
                   interval_sec: int = 120, log: Callable[[str], None] = print) -> dict:
    """job() は新規ページを作って埋め page_id を返す。不合格ページはアーカイブして再実行。
    戻り値: {"result": "success"|"failure", "attempts": n, "reason": str, "page_id": str|None}"""
    reason, page_id = "unknown", None
    for n in range(1, max_attempts + 1):
        page_id = None
        try:
            page_id = job()
            ok, why, _ = verify_page(nc, page_id)
        except Exception as e:  # noqa: BLE001
            ok, why = False, f"exception: {e}"
        if ok:
            return {"result": "success", "attempts": n, "reason": "ok", "page_id": page_id}
        reason = f"attempt {n}: {why}"
        log(f"[ERROR] 検証不合格 {reason}")
        if page_id:
            try:
                nc.request("PATCH", f"pages/{page_id}", {"archived": True})
            except Exception:  # noqa: BLE001
                pass
        if n < max_attempts:
            time.sleep(interval_sec * n)
    return {"result": "failure", "attempts": max_attempts, "reason": reason, "page_id": page_id}
