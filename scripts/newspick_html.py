"""Newspick Top Pick HTML 生成 + Notion「本日のトレンド」直後へのリンク挿入（標準ライブラリのみ）

    from newspick_verify import NotionClient
    from newspick_html import publish_top_pick_html
    msg = publish_top_pick_html(nc, page_id, out_dir, date_str, base_url="https://example.com/np")

base_url 未指定なら file:// URL。Notion が拒否したらパスをテキストで挿入（フォールバック）。
base_url 指定時は {base_url}/{date}.html。二重挿入はしない。
"""
import datetime
import html
from pathlib import Path

from newspick_verify import NotionClient, NotionError, TREND_KEY, plain, top_pick_toggles

LINK_LABEL = "📄 Top Pick HTML版"


def _rich_html(rich: list[dict]) -> str:
    out = []
    for t in rich:
        s = html.escape(t.get("plain_text", ""))
        if t.get("annotations", {}).get("bold"):
            s = f"<strong>{s}</strong>"
        href = t.get("href") or (t.get("text", {}).get("link") or {}).get("url")
        if href and href.startswith(("http://", "https://")):
            s = f'<a href="{html.escape(href, quote=True)}" target="_blank" rel="noopener">{s}</a>'
        out.append(s)
    return "".join(out)


def render_html(nc: NotionClient, date_str: str, blocks: list[dict]) -> str:
    items = []
    for tg in top_pick_toggles(blocks):
        paras = [f"<p>{_rich_html(c[c['type']]['rich_text'])}</p>"
                 for c in nc.children(tg["id"]) if c.get(c["type"], {}).get("rich_text")]
        title = html.escape(plain(tg)) or "(無題)"
        items.append(f"<article><h2>{title}</h2>{''.join(paras)}</article>")
    body = "\n".join(items) or "<p>Top Pick はありません。</p>"
    return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{date_str} AI ニュース Top Pick</title>
<style>
body{{margin:0;background:#f4f5f7;font-family:'Hiragino Sans','Yu Gothic','Meiryo',sans-serif;color:#222;line-height:1.7}}
.wrap{{max-width:760px;margin:0 auto;padding:24px 16px}}
h1{{font-size:22px;border-bottom:3px solid #d33;padding-bottom:8px}}
article{{background:#fff;border-radius:10px;padding:16px 20px;margin:16px 0;box-shadow:0 1px 4px rgba(0,0,0,.1)}}
article h2{{font-size:18px;margin:0 0 8px}} article p{{margin:6px 0;font-size:15px}}
a{{color:#0b57d0;word-break:break-all}} .foot{{color:#888;font-size:12px}}
</style></head><body><div class="wrap">
<h1>🔴 {date_str} AI ニュース Top Pick</h1>
{body}
<p class="foot">Generated {datetime.datetime.now():%Y-%m-%d %H:%M}</p>
</div></body></html>
"""


def _para(rich: list[dict]) -> dict:
    return {"object": "block", "type": "paragraph", "paragraph": {"rich_text": rich}}


def publish_top_pick_html(nc: NotionClient, page_id: str, out_dir: Path, date_str: str,
                          base_url: str = "") -> str:
    """HTML を out_dir/{date}.html に書き、Notion にリンクを挿入。結果メッセージを返す（例外は投げない）"""
    try:
        blocks = nc.children(page_id)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{date_str}.html"
        path.write_text(render_html(nc, date_str, blocks), encoding="utf-8")
        if any(b["type"] == "paragraph" and plain(b).startswith(LINK_LABEL) for b in blocks):
            return "html ok (link already present)"
        trend = next((b for b in blocks if b["type"] == "heading_1" and TREND_KEY in plain(b)), None)
        # トレンド見出しが無い日はサマリー callout の直下に挿入
        anchor = trend or next((b for b in blocks if b["type"] == "callout"), None)
        if not anchor:
            return "html generated; no anchor block (trend heading / callout) for link"
        url = f"{base_url.rstrip('/')}/{date_str}.html" if base_url else path.resolve().as_uri()
        try:
            nc.request("PATCH", f"blocks/{page_id}/children", {
                "children": [_para([{"type": "text", "text": {"content": LINK_LABEL, "link": {"url": url}}}])],
                "after": anchor["id"]})
            return f"html ok (link {url})"
        except NotionError:
            if base_url:
                raise
            nc.request("PATCH", f"blocks/{page_id}/children", {
                "children": [_para([{"type": "text", "text": {"content": f"{LINK_LABEL}: {path}"}}])],
                "after": anchor["id"]})
            return "html ok (text fallback: file:// rejected)"
    except Exception as e:  # noqa: BLE001
        return f"html error: {e}"


def build_index(out_dir: Path) -> None:
    """out_dir 内の YYYY-MM-DD.html を新しい順に並べた index.html を out_dir の親(docs/)に生成"""
    dates = sorted((p.stem for p in out_dir.glob("????-??-??.html")), reverse=True)
    rows = "\n".join(f'<li><a href="newspick/{d}.html">{d} AI ニュース Top Pick</a></li>' for d in dates)
    (out_dir.parent / "index.html").write_text(
        f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Newspick Top Pick 一覧</title>
<style>body{{font-family:'Hiragino Sans','Yu Gothic','Meiryo',sans-serif;max-width:760px;margin:0 auto;padding:24px 16px;line-height:1.9}}</style>
</head><body><h1>Newspick Top Pick 一覧</h1><ul>
{rows}
</ul></body></html>
""", encoding="utf-8")
