"""Newspick Top Pick HTML 生成 + Notion「本日のトレンド」直後へのリンク挿入（標準ライブラリのみ）

    from newspick_verify import NotionClient
    from newspick_html import publish_top_pick_html
    msg = publish_top_pick_html(nc, page_id, out_dir, date_str, base_url="https://example.com/np")

base_url 未指定なら file:// URL。Notion が拒否したらパスをテキストで挿入（フォールバック）。
base_url 指定時は {base_url}/{date}.html。二重挿入はしない。

HTML は 1:1（1080x1080 基準）のスライドデッキ: 表紙（画像なし・見出し一覧）→ Top Pick 記事（出来事・要因／影響の整理・打ち手）→ まとめ表。
約700px幅の埋め込みでも読めるよう、文字は 22px 以上（700px 表示で実効 14px 以上）。文は切り捨てず、収まらなければページを分ける。
画像は newspick_images が og:image 等の URL を取得し、元 URL を hotlink（保存しない・出典名併記）。取得失敗は orb＋アイコンにフォールバック。
追加の LLM 呼び出しは無し（Notion の要約・要因・ビジネス影響・インパクトを使う）。項目が無い旧ページはある項目だけで構成する。
←→キー・クリック・スワイプで移動、印刷時は 1 スライド 1 ページ（正方形）。JS/CSS はインライン、外部リソースなし。
"""
import datetime
import html
import logging
import os
import re
from pathlib import Path

from newspick_checks import EXTRA_FIELDS, LINK_LABEL, is_html_embed
from newspick_diagram import impact_meter
from newspick_images import fetch_media
from newspick_verify import NotionClient, NotionError, TREND_KEY, plain, top_pick_toggles

_EMOJI_HEAD = re.compile(r"^[^\w「『（(\[]+\s*")  # 先頭の絵文字・記号を除去


def _strip_lead(s: str) -> str:
    return _EMOJI_HEAD.sub("", s.strip()).strip()


def _parse_article(nc: NotionClient, tg: dict) -> dict:
    """Top Pick トグル内の段落（📅 / 📝 / 💼 / 📊 / 🔗）を項目別に取り出す"""
    a = {"title": _strip_lead(plain(tg)) or "(無題)", "date": "", "source": "", "cat": "",
         "summary": "", "biz": "", "impact": "", "level": "", "url": "",
         **dict.fromkeys(EXTRA_FIELDS, "")}
    for c in nc.children(tg["id"]):
        rich = c.get(c.get("type", ""), {}).get("rich_text")
        if not rich:
            continue
        text = "".join(t.get("plain_text", "") for t in rich).strip()
        for t in rich:
            href = t.get("href") or (t.get("text", {}).get("link") or {}).get("url")
            if href and href.startswith(("http://", "https://")) and not a["url"]:
                a["url"] = href
        extra = next((k for k, (mark, label) in EXTRA_FIELDS.items() if text.startswith(f"{mark} {label}:")), None)
        if extra:
            a[extra] = text.split(":", 1)[1].strip()
        elif text.startswith("📅"):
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


def _link(url: str, label: str) -> str:
    if not url.startswith(("http://", "https://")):
        return html.escape(label)
    return f'<a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener">{html.escape(label)}</a>'


_DECK_CSS = """
:root{--ink:#0c0a09;--body:#33302e;--muted:#6b655e;--hair:#e7e5e4;--strong:#f0efed;--canvas:#f5f5f5;--pill:#292524;
--mint:#a7e5d3;--peach:#f4c5a8;--lav:#c8b8e0;--sky:#a8c8e8;
--serif:"EB Garamond","Hiragino Mincho ProN","Yu Mincho",Georgia,"Times New Roman",serif;
--sans:Inter,"Hiragino Sans","Yu Gothic Medium","Yu Gothic","Meiryo","Helvetica Neue",Arial,sans-serif}
*{box-sizing:border-box}
html,body{margin:0;background:var(--canvas);color:var(--ink);font-family:var(--sans);letter-spacing:.15px}
a{color:var(--ink);text-decoration:underline;text-underline-offset:3px;text-decoration-color:var(--muted)}
.slide{--fs:26px;position:relative;width:1080px;height:1080px;background:#fff;overflow:hidden;padding:36px 52px 0;display:flex;flex-direction:column;page-break-after:always}
.slide::before{content:"";position:absolute;right:-140px;top:-170px;width:420px;height:420px;border-radius:50%;
background:radial-gradient(circle at 40% 40%,var(--peach),var(--lav) 55%,rgba(200,184,224,0) 72%);opacity:.3;pointer-events:none}
.slide>*{position:relative}
.top{display:flex;gap:14px;align-items:center;flex:0 0 auto;font-size:22px}
.badge{display:inline-block;background:var(--strong);font-size:22px;font-weight:600;padding:3px 16px;border-radius:9999px}
.top .no{margin-left:auto;font-family:var(--serif);font-size:26px;color:var(--muted)}
.slide h1{margin:14px 0 0;font-family:var(--serif);font-weight:400;font-size:40px;line-height:1.3;flex:0 0 auto;word-break:auto-phrase}
.slide h1.long{font-size:34px}
.c{flex:1;min-height:0;margin:20px 0 0;display:flex;flex-direction:column;gap:20px;overflow:hidden}
.c>*{flex:0 0 auto}
.fg{margin:0}
.pic{position:relative;width:100%;height:300px;overflow:hidden;display:flex;align-items:center;justify-content:center;
background:radial-gradient(circle at 30% 30%,var(--peach),var(--lav) 55%,var(--sky) 100%)}
.pic .ico{opacity:.55}
.pic img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;display:block;background:#fff}
.fg figcaption{margin-top:4px;font-size:22px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sec{border-top:2px solid var(--ink);padding-top:10px}
.sec h2{margin:0 0 6px;font-size:24px;font-weight:700}
.sec p{margin:0;font-size:var(--fs);line-height:1.5;color:var(--body)}
.sec.hi{border:0;background:var(--pill);padding:12px 22px 14px}
.sec.hi h2{color:var(--mint)}
.sec.hi p{color:#fff}
.slide table{border-collapse:collapse;width:100%;table-layout:fixed}
.slide th,.slide td{text-align:left;vertical-align:top;overflow-wrap:anywhere;border-bottom:1px solid var(--hair)}
.slide table.bi th{width:220px;background:var(--strong);padding:8px 12px;font-size:22px;line-height:1.45;border-bottom:3px solid #fff}
.slide table.bi td{padding:8px 0 8px 18px;font-size:var(--fs);line-height:1.4;color:var(--body)}
.slide table.mx th{font-size:22px;border-bottom:2px solid var(--ink);padding:0 12px 8px 0}
.slide table.mx td{font-size:24px;line-height:1.45;padding:12px 14px 12px 0;color:var(--body)}
.slide table.mx td.t{color:var(--ink);font-weight:600}
.slide table.mx td.n{font-family:var(--serif);color:var(--muted);font-size:28px}
.meter{display:flex;align-items:center;gap:12px;font-size:22px;font-weight:700}
.meter svg{width:90px;height:21px}
.foot{flex:0 0 auto;display:flex;justify-content:space-between;gap:20px;margin:14px 0 0;padding:10px 150px 16px 0;border-top:1px solid var(--hair);font-size:22px;color:var(--muted)}
.foot span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cover{background:#fafafa}
.cover::before{right:auto;left:200px;top:-60px;width:720px;height:720px;opacity:.45;
background:radial-gradient(circle at 35% 35%,var(--mint),var(--sky) 38%,var(--lav) 62%,rgba(200,184,224,0) 74%)}
.cover .meta{font-size:24px;font-weight:600;color:var(--body)}
.slide.cover h1{font-size:60px;font-weight:300;margin-top:4px}
.cover .c{gap:12px}
.cc{display:grid;grid-template-columns:64px 1fr;gap:12px;background:rgba(255,255,255,.86);border:1px solid var(--hair);padding:12px 20px;text-decoration:none}
.cc .n{font-family:var(--serif);font-size:36px;line-height:1.2;color:var(--muted)}
.cc .h{display:block;font-size:var(--fs);font-weight:600;line-height:1.4;word-break:auto-phrase}
.cc .m{display:block;font-size:22px;color:var(--muted);margin-top:2px}
.pager{position:fixed;right:8px;bottom:6px;display:flex;gap:6px;z-index:9}
.pager button{border:0;background:var(--pill);color:#fff;width:32px;height:32px;font-size:15px;cursor:pointer}
@media screen{
.js body{overflow:hidden}
.js .slide{visibility:hidden;position:absolute;left:50%;top:50%;margin:-540px 0 0 -540px;transform:scale(var(--k,1));transform-origin:center}
.js .slide.on{visibility:visible}
}
@page{size:1080px 1080px;margin:0}
@media print{
html,body{background:#fff}
*{-webkit-print-color-adjust:exact;print-color-adjust:exact}
.slide{margin:0;break-after:page}
.pager{display:none}
}
"""

# 非表示スライドも visibility:hidden で寸法を持つため、はみ出しを測って画像高さ→本文サイズの順に調整（下限 22px）
_DECK_JS = """
(function(){var s=[].slice.call(document.querySelectorAll('.slide')),i=0,n=s.length;
function fit(){s.forEach(function(e){var c=e.querySelector('.c'),f=30,h=300,p=e.querySelector('.pic');if(e.classList.contains('cover'))f=28;
function set(){e.style.setProperty('--fs',f+'px');if(p)p.style.height=h+'px'}function over(){return c.scrollHeight>c.clientHeight+1}set();
while(over()&&f>26){f--;set()}while(over()&&p&&h>200){h-=20;set()}while(over()&&f>22){f--;set()}})}
function k(){var v=Math.min(innerWidth/1080,innerHeight/1080);document.documentElement.style.setProperty('--k',v)}
function show(j){i=Math.max(0,Math.min(n-1,j));s.forEach(function(e,x){e.classList.toggle('on',x===i)});
if(history.replaceState)history.replaceState(null,'','#'+(i+1))}
function go(d){show(i+d)}
function hash(){var h=parseInt(location.hash.slice(1),10);show(isNaN(h)?0:h-1)}
addEventListener('resize',k);k();fit();addEventListener('load',fit);hash();addEventListener('hashchange',hash);
addEventListener('keydown',function(e){var c=e.key;
if(c==='ArrowRight'||c==='PageDown'||c===' ')go(1);else if(c==='ArrowLeft'||c==='PageUp')go(-1);
else if(c==='Home')show(0);else if(c==='End')show(n-1)});
addEventListener('click',function(e){var g=e.target.closest('[data-go]');if(g){e.preventDefault();show(parseInt(g.getAttribute('data-go'),10)-1);return}
if(e.target.closest('a,button'))return;go(e.clientX<innerWidth*0.3?-1:1)});
var x0=null;addEventListener('touchstart',function(e){x0=e.touches[0].clientX},{passive:true});
addEventListener('touchend',function(e){if(x0===null)return;var d=e.changedTouches[0].clientX-x0;x0=null;if(Math.abs(d)>40)go(d<0?1:-1)});
document.getElementById('prev').onclick=function(){go(-1)};document.getElementById('next').onclick=function(){go(1)};
})();
"""

_ICON = ('<svg class="ico" width="72" height="72" viewBox="0 0 72 72" fill="none" stroke="#0c0a09" stroke-width="3" aria-hidden="true">'
         '<rect x="12" y="10" width="48" height="52"/><path d="M22 24h28M22 34h28M22 44h16"/></svg>')

_BODY_W = 976      # 1080 - 左右余白
_CAPACITY = 780    # 見出しを除く本文領域の高さ(px)の目安。超える分は次ページへ（最終調整は JS の fit）


def _lines(text: str, width: int, size: int = 26) -> int:
    """折り返し行数の見積り（全角=1文字、半角=0.55文字）"""
    units = sum(0.55 if ord(c) < 0x2000 else 1.0 for c in text)
    return max(1, -int(-units * size // (width * 0.95)))


def _paginate(blocks: list[tuple[str, int]], capacity: int = _CAPACITY) -> list[list[str]]:
    """(HTML, 見積り高さ) を順に詰める。ブロックは分割せず、本文は切り捨てない"""
    pages: list[list[str]] = [[]]
    used = 0
    for markup, height in blocks:
        if pages[-1] and used + height > capacity:
            pages.append([])
            used = 0
        pages[-1].append(markup)
        used += height + 20
    return pages


def _title(a: dict) -> str:
    t = a.get("headline") or a["title"]
    return re.sub(r"\s+[-－–|｜]\s+[^-－–|｜]{2,24}$", "", t.strip())  # 末尾の「 - 媒体名」を除去


def _media(a: dict, m: dict | None) -> tuple[str, str, str]:
    """(画像URL, 媒体名, 記事URL) — 画像取得に失敗した場合は画像URLが空"""
    m = m or {}
    return m.get("image") or "", m.get("site") or a["source"] or "記事", m.get("url") or a["url"]


def _figure(img: str, site: str) -> str:
    """画像は元 URL を hotlink（保存・再配布しない）。読めない場合は枠の orb＋アイコンが残る"""
    return (f'<figure class="fg"><div class="pic">{_ICON}<img src="{html.escape(img, quote=True)}" alt="" '
            f'referrerpolicy="no-referrer" onerror="this.remove()"></div>'
            f'<figcaption>画像: {html.escape(site)}（出典元より引用）</figcaption></figure>')


def _section(label: str, text: str, cls: str = "") -> tuple[str, int]:
    markup = f'<div class="sec{cls}"><h2>{label}</h2><p>{html.escape(text)}</p></div>'
    return markup, _lines(text, _BODY_W - (44 if cls else 0)) * 40 + (70 if cls else 48)


def _meter(level: str) -> str:
    return f'<span class="meter">インパクト{impact_meter(level)}<span>{html.escape(level or "-")}</span></span>'


def _business_table(a: dict) -> tuple[str, int] | None:
    rows = [(label, a[key]) for key, (_, label) in EXTRA_FIELDS.items() if key != "factors" and a.get(key)]
    if not rows:
        return None
    body = "".join(f"<tr><th>{html.escape(k)}</th><td>{html.escape(v)}</td></tr>" for k, v in rows)
    height = sum(max(_lines(k, 196, 22) * 32, _lines(v, _BODY_W - 240, 24) * 34) + 19 for k, v in rows)
    return f'<div class="sec"><h2>ビジネスへの影響の整理</h2><table class="bi">{body}</table></div>', height + 46


def _article_pages(a: dict, m: dict | None) -> list[list[str]]:
    """記事1件分のページ（本文ブロックのリスト）。追加項目がある記事は「何が・なぜ」と「影響・打ち手」の2面"""
    img, site, _ = _media(a, m)
    first, second = [], []
    if img:
        first.append((_figure(img, site), 270))  # 収まらなければ JS が画像→文字の順に調整
    if a["summary"]:
        first.append(_section("出来事", a["summary"]))
    if a.get("factors"):
        first.append(_section("要因（背景）", a["factors"]))
    table = _business_table(a)
    if a["impact"]:
        second.append(_section("影響", a["impact"]))
    if table:
        second.append(table)
    if a["biz"]:
        second.append(_section("打ち手", a["biz"], " hi"))
    if table or a.get("factors"):
        # 見積りは余裕を持たせ（最終調整は JS の fit）、2面で収まる記事が3面に割れないようにする
        return [p for blocks in (first, second) if blocks for p in _paginate(blocks, 860)]
    return _paginate(first + second)  # 旧形式ページ: 追加項目が無ければまとめて詰める


def _cover_slides(date_str: str, arts: list[dict], media: list, starts: list[int]) -> list[tuple]:
    """表紙は画像なし（番号付きの見出し一覧）。件数が多ければ複数面に分ける"""
    cards = []
    for i, a in enumerate(arts):
        meta = "　".join(x for x in (a["cat"], _media(a, media[i])[1]) if x)
        cards.append((f'<a class="cc" href="#{starts[i]}" data-go="{starts[i]}"><span class="n">{i + 1:02d}</span>'
                      f'<span><span class="h">{html.escape(_title(a))}</span><span class="m">{html.escape(meta)}</span></span></a>',
                      _lines(_title(a), _BODY_W - 118) * 37 + 56))
    pages = _paginate(cards, 820) if cards else [['<div class="sec"><p>該当する記事なし</p></div>']]
    top = f'<div class="top"><span class="meta">{html.escape(date_str)}　AI TOP PICK {len(arts)} 件</span></div>'
    return [(top, "今日のAIを1枚で", "".join(p), "AI Top Pick", " cover", "") for p in pages]


def _summary_slides(arts: list[dict]) -> list[tuple]:
    has_extra = any(a.get("affected") for a in arts)
    rows = []
    for i, a in enumerate(arts):
        mid = a.get("affected") or a["cat"]
        term = re.search(r"短期|中期|長期", a.get("horizon", ""))  # 詳細は記事ページに全文あり
        last = (term[0] if term else "-") if has_extra else a["level"]
        height = max(_lines(_title(a), 396, 24), _lines(mid, 390, 24)) * 35 + 25
        rows.append((f'<tr><td class="n">{i + 1:02d}</td><td class="t">{html.escape(_title(a))}</td>'
                     f'<td>{html.escape(mid)}</td><td>{html.escape(last)}</td></tr>', height - 20))
    if not rows:
        return []
    mid_head = "影響を受ける業界・機能" if has_extra else "分野"
    last_head = "時間軸" if has_extra else "インパクト"
    head = ('<table class="mx"><colgroup><col style="width:56px"><col style="width:400px"><col><col style="width:136px"></colgroup>'
            f'<tr><th>No.</th><th>出来事</th><th>{mid_head}</th><th>{last_head}</th></tr>')
    pages = _paginate(rows, 770)
    high = sum(1 for a in arts if a["level"].lower().startswith("high"))
    lead = f"本日の{len(arts)}件はいずれもインパクト High" if high == len(arts) else f"本日の{len(arts)}件のうち{high}件がインパクト High"
    out = []
    for p, rs in enumerate(pages):
        page = f"（{p + 1}/{len(pages)}）" if len(pages) > 1 else ""
        out.append(('<div class="top"><span class="badge">SUMMARY</span></div>', lead + page,
                    head + "".join(rs) + "</table>", "AI Top Pick", "", ""))
    return out


def render_deck(date_str: str, arts: list[dict], media: list) -> str:
    """arts と同じ長さの media（画像URL・媒体名。空 dict/None 可）から HTML 全体を生成"""
    media = list(media) + [None] * (len(arts) - len(media))
    pages = [_article_pages(a, m) for a, m in zip(arts, media)]
    n_cover = len(_cover_slides(date_str, arts, media, [0] * len(arts)))
    starts, no = [], n_cover + 1
    for p in pages:
        starts.append(no)
        no += len(p)
    slides = _cover_slides(date_str, arts, media, starts)
    for i, (a, m, ps) in enumerate(zip(arts, media, pages), 1):
        _, site, url = _media(a, m)
        src = "出典: " + _link(url, site) + (f"（{html.escape(a['date'])}）" if a["date"] else "")
        for p, body in enumerate(ps, 1):
            part = f"（{p}/{len(ps)}）" if len(ps) > 1 else ""
            top = (f'<div class="top"><span class="badge">{html.escape(a["cat"] or "AI NEWS")}</span>'
                   f'{_meter(a["level"])}<span class="no">No.{i:02d}{part}</span></div>')
            slides.append((top, _title(a), "".join(body), src, "", "article"))
    slides += _summary_slides(arts)
    out = []
    for n, (top, title, body, foot, cls, kind) in enumerate(slides, 1):
        long_cls = ' class="long"' if len(title) > 46 else ""
        data = f' data-kind="{kind}"' if kind else ""
        out.append(f'<section class="slide{cls}"{data}>{top}<h1{long_cls}>{html.escape(title)}</h1><div class="c">{body}</div>'
                   f'<div class="foot"><span>{foot}　{html.escape(date_str)}</span><span>{n} / {len(slides)}</span></div></section>')
    nl = "\n"
    return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{date_str} AI ニュース Top Pick</title>
<script>document.documentElement.className='js'</script>
<style>{_DECK_CSS}</style></head><body>
{nl.join(out)}
<div class="pager"><button id="prev" aria-label="前へ">←</button><button id="next" aria-label="次へ">→</button></div>
<script>{_DECK_JS}</script>
</body></html>
"""


def render_html(nc: NotionClient, date_str: str, blocks: list[dict]) -> str:
    arts = [_parse_article(nc, tg) for tg in top_pick_toggles(blocks)]
    try:  # 画像URLの取得のみ（HTTP GET。LLM 呼び出しなし）。失敗は orb フォールバック
        media = fetch_media(arts)
    except Exception as e:  # noqa: BLE001
        logging.getLogger("newspick").warning("画像取得で例外（画像なしで継続）: %s", e)
        media = [None] * len(arts)
    if os.environ.get("VISUAL_SPECS") == "1":  # 任意: Gemini 図解スペックの見出しを採用（既定OFF・追加API呼び出しあり）
        from newspick_visual import generate_specs
        for a, sp in zip(arts, generate_specs(arts)):
            if sp:
                a["headline"] = sp["headline"]
    return render_deck(date_str, arts, media)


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
        has_embed = any(map(is_html_embed, blocks))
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
