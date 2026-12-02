"""Newspick Top Pick HTML 生成 + Notion「本日のトレンド」直後へのリンク挿入（標準ライブラリのみ）

    from newspick_verify import NotionClient
    from newspick_html import publish_top_pick_html
    msg = publish_top_pick_html(nc, page_id, out_dir, date_str, base_url="https://example.com/np")

base_url 未指定なら file:// URL。Notion が拒否したらパスをテキストで挿入（フォールバック）。
base_url 指定時は {base_url}/{date}.html。二重挿入はしない。

HTML は 16:9（1280x720 基準）のスライドデッキ: 表紙 → Top Pick 1記事1枚 → まとめ/出典一覧。
←→キー・クリック・スワイプで移動、印刷時は 1 スライド 1 ページ。JS/CSS はインライン、外部リソースなし。
"""
import datetime
import html
import logging
import re
from pathlib import Path

from newspick_verify import NotionClient, NotionError, TREND_KEY, plain, top_pick_toggles

LINK_LABEL = "📄 Top Pick HTML版"

_EMOJI_HEAD = re.compile(r"^[^\w「『（(\[]+\s*")  # 先頭の絵文字・記号を除去


def _strip_lead(s: str) -> str:
    return _EMOJI_HEAD.sub("", s.strip()).strip()


def _sentences(text: str) -> list[str]:
    """句点で文に分け、1文1項目にする（末尾の「。」は付けない）"""
    parts = [p.strip() for p in re.split(r"(?<=。)", text) if p.strip()]
    return [p.rstrip("。") for p in parts]


def _parse_article(nc: NotionClient, tg: dict) -> dict:
    """Top Pick トグル内の段落（📅 / 📝 / 💼 / 📊 / 🔗）を項目別に取り出す"""
    a = {"title": _strip_lead(plain(tg)) or "(無題)", "date": "", "source": "", "cat": "",
         "summary": "", "biz": "", "impact": "", "level": "", "url": ""}
    for c in nc.children(tg["id"]):
        rich = c.get(c.get("type", ""), {}).get("rich_text")
        if not rich:
            continue
        text = "".join(t.get("plain_text", "") for t in rich).strip()
        for t in rich:
            href = t.get("href") or (t.get("text", {}).get("link") or {}).get("url")
            if href and href.startswith(("http://", "https://")) and not a["url"]:
                a["url"] = href
        if text.startswith("📅"):
            for part in re.split(r"\s*\|\s*", text):
                if part.startswith("📅"):
                    a["date"] = _strip_lead(part)[:10]
                elif part.startswith("📌"):
                    a["source"] = _strip_lead(part)
                elif part.startswith("🏷"):
                    a["cat"] = _strip_lead(part)
        elif text.startswith("📝"):
            a["summary"] = _strip_lead(text)
        elif text.startswith("💼"):
            a["biz"] = re.sub(r"^ビジネス活用\s*[:：]\s*", "", _strip_lead(text))
        elif text.startswith("📊"):
            m = re.match(r"^📊\s*インパクト\s*\[([^\]]*)\]\s*[:：]\s*(.*)$", text, re.S)
            if m:
                a["level"], a["impact"] = m.group(1).strip(), m.group(2).strip()
            else:
                a["impact"] = re.sub(r"^インパクト\s*[:：]?\s*", "", _strip_lead(text))
    return a


def _ul(items: list[str]) -> str:
    if len(items) == 1:  # 1項目だけの箇条書きは地の文にする（§7.3）。文末の「。」は付けない
        return f"<p>{html.escape(items[0])}</p>"
    return "<ul>" + "".join(f"<li>{html.escape(i)}</li>" for i in items) + "</ul>"


def _link(url: str, label: str) -> str:
    if not url.startswith(("http://", "https://")):
        return html.escape(label)
    return f'<a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener">{html.escape(label)}</a>'


_DECK_CSS = """
:root{--ink:#0c0a09;--body:#4e4e4e;--muted:#777169;--hair:#e7e5e4;--strong:#f0efed;--canvas:#f5f5f5;--pill:#292524;
--mint:#a7e5d3;--peach:#f4c5a8;--lav:#c8b8e0;--sky:#a8c8e8;--rose:#e8b8c4;
--serif:"EB Garamond","Hiragino Mincho ProN","Yu Mincho",Georgia,"Times New Roman",serif;
--sans:Inter,"Hiragino Sans","Yu Gothic","Meiryo","Helvetica Neue",Arial,sans-serif}
*{box-sizing:border-box}
html,body{margin:0;background:var(--canvas);color:var(--ink);font-family:var(--sans);letter-spacing:.15px}
a{color:var(--ink);text-decoration:underline;text-underline-offset:3px;text-decoration-color:var(--muted)}
.slide{position:relative;width:1280px;height:720px;background:#fff;overflow:hidden;padding:44px 64px 0;display:flex;flex-direction:column;page-break-after:always}
.slide::before{content:"";position:absolute;right:-140px;top:-160px;width:420px;height:420px;border-radius:50%;
background:radial-gradient(circle at 40% 40%,var(--peach),var(--lav) 55%,rgba(200,184,224,0) 72%);opacity:.35;pointer-events:none}
.slide>*{position:relative}
.top{display:flex;gap:10px;align-items:center;height:26px;flex:0 0 auto}
.badge{display:inline-block;background:var(--strong);color:var(--ink);font-size:12px;font-weight:600;letter-spacing:.96px;padding:4px 10px;border-radius:9999px}
.slide h1{margin:14px 0 0;font-family:var(--serif);font-weight:300;font-size:29.3px;line-height:1.3;letter-spacing:-.2px;color:var(--ink);flex:0 0 auto;word-break:auto-phrase;max-width:1040px}
.c{flex:1;min-height:0;margin:26px 0 76px;display:flex;flex-direction:column;justify-content:center}
.cols{display:grid;grid-template-columns:1.1fr 1fr;gap:56px;align-items:start}
.col{display:flex;flex-direction:column;gap:30px}
.colh{font-family:var(--serif);font-weight:400;font-size:28px;line-height:1.2;color:var(--ink);border-bottom:2px solid var(--ink);padding-bottom:8px;margin:0 0 14px;display:flex;justify-content:space-between;align-items:flex-end}
.colh .badge{font-family:var(--sans)}
.col ul,.col p{margin:0;font-size:26px;line-height:1.55;color:var(--body)}
.col ul{padding-left:24px}
.col li{margin:0 0 12px}
.src{position:absolute;left:64px;right:64px;bottom:50px;font-size:12px;color:var(--muted);height:16px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.foot{position:absolute;left:64px;right:64px;bottom:14px;padding-top:7px;border-top:1px solid var(--hair);display:flex;justify-content:space-between;font-size:12px;color:var(--muted)}
.foot b{color:var(--ink);font-weight:500}
.cover{background:#fafafa;padding-top:0;justify-content:center}
.cover::before{right:auto;left:380px;top:70px;width:640px;height:640px;opacity:.55;
background:radial-gradient(circle at 35% 35%,var(--mint),var(--sky) 38%,var(--lav) 62%,rgba(232,184,196,0) 74%)}
.cover .big{font-family:var(--serif);font-weight:300;font-size:80px;line-height:1.05;letter-spacing:-1.9px;margin:0}
.cover .sub{font-size:24px;color:var(--body);margin-top:22px;font-weight:400}
.cover .meta{font-size:12px;font-weight:600;letter-spacing:.96px;color:var(--muted);margin-bottom:22px}
.slide table{border-collapse:collapse;width:100%;flex:0 0 auto}
.slide th{text-align:left;font-size:24px;font-weight:700;color:var(--ink);padding:0 12px 10px 0;border-bottom:2px solid var(--ink)}
.slide td{font-size:21px;line-height:1.35;color:var(--body);padding:11px 12px 11px 0;border-bottom:1px solid var(--hair);vertical-align:middle}
.slide tr:last-child td{border-bottom:0}
.slide td.n{width:64px;color:var(--muted)}
.slide td.s,.slide td.l{white-space:nowrap}
.slide td.t{color:var(--ink);font-weight:500}
.pager{position:fixed;right:16px;bottom:14px;display:flex;gap:8px;z-index:9}
.pager button{border:0;background:var(--pill);color:#fff;border-radius:0;width:40px;height:40px;font-size:16px;cursor:pointer}
@media screen{
.js body{overflow:hidden}
.js .slide{display:none;position:absolute;left:50%;top:50%;margin:-360px 0 0 -640px;transform:scale(var(--k,1));transform-origin:center;box-shadow:0 4px 16px rgba(0,0,0,.04);border:1px solid var(--hair)}
.js .slide.on{display:flex}
}
@page{size:338.67mm 190.5mm;margin:0}
@media print{
html,body{background:#fff}
.slide{margin:0;transform:none;box-shadow:none;break-after:page}
.pager{display:none}
}
"""

_DECK_JS = """
(function(){var s=[].slice.call(document.querySelectorAll('.slide')),i=0,n=s.length;
function k(){var v=Math.min(innerWidth/1280,innerHeight/720);document.documentElement.style.setProperty('--k',v)}
function show(j){i=Math.max(0,Math.min(n-1,j));s.forEach(function(e,x){e.classList.toggle('on',x===i)});
if(history.replaceState)history.replaceState(null,'','#'+(i+1))}
function go(d){show(i+d)}
addEventListener('resize',k);k();
var h=parseInt(location.hash.slice(1),10);show(isNaN(h)?0:h-1);
addEventListener('keydown',function(e){var c=e.key;
if(c==='ArrowRight'||c==='PageDown'||c===' ')go(1);else if(c==='ArrowLeft'||c==='PageUp')go(-1);
else if(c==='Home')show(0);else if(c==='End')show(n-1)});
addEventListener('click',function(e){if(e.target.closest('a,button'))return;go(e.clientX<innerWidth*0.3?-1:1)});
var x0=null;addEventListener('touchstart',function(e){x0=e.touches[0].clientX},{passive:true});
addEventListener('touchend',function(e){if(x0===null)return;var d=e.changedTouches[0].clientX-x0;x0=null;if(Math.abs(d)>40)go(d<0?1:-1)});
document.getElementById('prev').onclick=function(){go(-1)};document.getElementById('next').onclick=function(){go(1)};
})();
"""


def _foot(date_str: str, n: int, total: int) -> str:
    return f'<div class="foot"><span><b>AI Top Pick</b>　{html.escape(date_str)}</span><span>{n} / {total}</span></div>'


def render_html(nc: NotionClient, date_str: str, blocks: list[dict]) -> str:
    arts = [_parse_article(nc, tg) for tg in top_pick_toggles(blocks)]
    total = 1 + max(len(arts), 1) + 1  # 表紙 + 記事(0件でも1枚) + まとめ
    slides: list[str] = []

    slides.append(
        f'<section class="slide cover"><div class="meta">{html.escape(date_str)}</div>'
        f'<h1 class="big">AI Top Pick</h1><div class="sub">本日の注目AIニュース {len(arts)} 件</div>'
        f'{_foot(date_str, 1, total)}</section>')

    for i, a in enumerate(arts, 2):
        level = f'<span class="badge">{html.escape(a["level"])}</span>' if a["level"] else ""
        top = f'<div class="top"><span class="badge">{html.escape(a["cat"] or "AI NEWS")}</span></div>'
        left = f'<div class="col"><div><div class="colh">要約</div>{_ul(_sentences(a["summary"]))}</div></div>'
        right = ('<div class="col">'
                 f'<div><div class="colh">ビジネス活用</div>{_ul(_sentences(a["biz"]))}</div>'
                 f'<div><div class="colh"><span>インパクト</span>{level}</div>{_ul(_sentences(a["impact"]))}</div>'
                 '</div>')
        src = "出典: " + _link(a["url"], a["source"] or "記事") + (f"（{html.escape(a['date'])}）" if a["date"] else "")
        slides.append(
            f'<section class="slide">{top}<h1>{html.escape(a["title"])}</h1>'
            f'<div class="c"><div class="cols">{left}{right}</div></div>'
            f'<div class="src">{src}</div>{_foot(date_str, i, total)}</section>')
    if not arts:
        slides.append(
            f'<section class="slide"><div class="top"></div><h1>本日の Top Pick はなし</h1>'
            f'<div class="c"><div class="col"><ul><li>該当する記事なし</li></ul></div></div>{_foot(date_str, 2, total)}</section>')

    rows = "".join(
        f'<tr><td class="n">{k}</td><td class="t">{html.escape(a["title"])}</td>'
        f'<td class="s">{_link(a["url"], a["source"] or "記事")}</td><td class="l">{html.escape(a["level"])}</td></tr>'
        for k, a in enumerate(arts, 1))
    table = (f'<table><tr><th>No.</th><th>記事</th><th>出典</th><th>インパクト</th></tr>{rows}</table>'
             if arts else '<div class="col"><ul><li>該当する記事なし</li></ul></div>')
    slides.append(
        f'<section class="slide"><div class="top"><span class="badge">SOURCES</span></div>'
        f'<h1>本日の Top Pick は {len(arts)} 件、出典は以下のとおり</h1>'
        f'<div class="c">{table}</div>{_foot(date_str, total, total)}</section>')

    nl = "\n"
    return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{date_str} AI ニュース Top Pick</title>
<script>document.documentElement.className='js'</script>
<style>{_DECK_CSS}</style></head><body>
{nl.join(slides)}
<div class="pager"><button id="prev" aria-label="前へ">←</button><button id="next" aria-label="次へ">→</button></div>
<script>{_DECK_JS}</script>
</body></html>
"""


def _para(rich: list[dict]) -> dict:
    return {"object": "block", "type": "paragraph", "paragraph": {"rich_text": rich}}


def _insert_embed(nc: NotionClient, page_id: str, after_id: str, url: str) -> str:
    """リンク段落の直後に embed ブロックを挿入。失敗してもリンクは残し警告を返す（例外は投げない）"""
    try:
        nc.request("PATCH", f"blocks/{page_id}/children", {
            "children": [{"object": "block", "type": "embed", "embed": {"url": url}}],
            "after": after_id})
        return "embed ok"
    except Exception as e:  # noqa: BLE001
        logging.getLogger("newspick").warning("embed 挿入失敗（リンクのみ残す）: %s", e)
        return f"embed warn: {e}"


def publish_top_pick_html(nc: NotionClient, page_id: str, out_dir: Path, date_str: str,
                          base_url: str = "") -> str:
    """HTML を out_dir/{date}.html に書き、Notion にリンク＋embed を挿入。結果メッセージを返す（例外は投げない）

    base_url 指定時の公開 URL は {base_url}/newspick/{date}.html（out_dir=docs/newspick の公開パス）。
    """
    try:
        blocks = nc.children(page_id)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{date_str}.html"
        path.write_text(render_html(nc, date_str, blocks), encoding="utf-8")
        has_embed = any(b["type"] == "embed" for b in blocks)
        link_blk = next((b for b in blocks if b["type"] == "paragraph" and plain(b).startswith(LINK_LABEL)), None)
        url = f"{base_url.rstrip('/')}/newspick/{date_str}.html" if base_url else path.resolve().as_uri()
        if link_blk:
            if has_embed or not base_url:
                return "html ok (link already present)"
            return f"html ok (link already present; {_insert_embed(nc, page_id, link_blk['id'], url)})"
        trend = next((b for b in blocks if b["type"] == "heading_1" and TREND_KEY in plain(b)), None)
        # トレンド見出しが無い日はサマリー callout の直下に挿入
        anchor = trend or next((b for b in blocks if b["type"] == "callout"), None)
        if not anchor:
            return "html generated; no anchor block (trend heading / callout) for link"
        try:
            res = nc.request("PATCH", f"blocks/{page_id}/children", {
                "children": [_para([{"type": "text", "text": {"content": LINK_LABEL, "link": {"url": url}}}])],
                "after": anchor["id"]})
            msg = f"html ok (link {url})"
            # embed は https 公開URLのときのみ（file:// は埋め込めない）
            if base_url and not has_embed:
                link_id = (res or {}).get("results", [{}])[0].get("id") if isinstance(res, dict) else None
                msg += "; " + (_insert_embed(nc, page_id, link_id, url) if link_id else "embed warn: link id 不明")
            return msg
        except NotionError:
            if base_url:
                raise
            nc.request("PATCH", f"blocks/{page_id}/children", {
                "children": [_para([{"type": "text", "text": {"content": f"{LINK_LABEL}: {path}"}}])],
                "after": anchor["id"]})
            return "html ok (text fallback: file:// rejected)"
    except Exception as e:  # noqa: BLE001
        return f"html error: {e}"


_INDEX_CSS = """
:root{--ink:#0c0a09;--body:#4e4e4e;--muted:#777169;--hair:#e7e5e4;--strong:#f0efed;--canvas:#f5f5f5;
--serif:"EB Garamond","Hiragino Mincho ProN","Yu Mincho",Georgia,"Times New Roman",serif;
--sans:Inter,"Hiragino Sans","Yu Gothic","Meiryo","Helvetica Neue",Arial,sans-serif}
*{box-sizing:border-box}
body{margin:0;background:var(--canvas);color:var(--ink);font-family:var(--sans);letter-spacing:.15px;line-height:1.6;
background-image:radial-gradient(circle at 85% -5%,rgba(244,197,168,.45),rgba(200,184,224,.25) 30%,rgba(245,245,245,0) 55%)}
.wrap{max-width:760px;margin:0 auto;padding:72px 24px 96px}
.badge{display:inline-block;background:var(--strong);font-size:12px;font-weight:600;letter-spacing:.96px;padding:4px 10px;border-radius:9999px}
h1{font-family:var(--serif);font-weight:300;font-size:48px;line-height:1.1;letter-spacing:-.96px;margin:16px 0 40px}
ul{list-style:none;margin:0;padding:0;background:#fff;border:1px solid var(--hair);border-radius:16px;box-shadow:0 4px 16px rgba(0,0,0,.04);overflow:hidden}
li+li{border-top:1px solid var(--hair)}
li a{display:flex;justify-content:space-between;gap:16px;padding:16px 24px;color:var(--ink);text-decoration:none;font-size:16px}
li a:hover{background:var(--strong)}
li a span+span{color:var(--muted);font-size:14px}
"""


def build_index(out_dir: Path) -> None:
    """out_dir 内の YYYY-MM-DD.html を新しい順に並べた index.html を out_dir の親(docs/)に生成"""
    dates = sorted((p.stem for p in out_dir.glob("????-??-??.html")), reverse=True)
    rows = "\n".join(f'<li><a href="newspick/{d}.html"><span>{d}</span><span>AI Top Pick</span></a></li>' for d in dates)
    (out_dir.parent / "index.html").write_text(
        f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Newspick Top Pick 一覧</title>
<style>{_INDEX_CSS}</style>
</head><body><div class="wrap"><span class="badge">NEWSPICK</span><h1>Top Pick 一覧</h1><ul>
{rows}
</ul></div></body></html>
""", encoding="utf-8")
