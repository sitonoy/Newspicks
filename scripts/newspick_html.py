"""Newspick Top Pick HTML 生成 + Notion「本日のトレンド」直後へのリンク挿入（標準ライブラリのみ）

    from newspick_verify import NotionClient
    from newspick_html import publish_top_pick_html
    msg = publish_top_pick_html(nc, page_id, out_dir, date_str, base_url="https://example.com/np")

base_url 未指定なら file:// URL。Notion が拒否したらパスをテキストで挿入（フォールバック）。
base_url 指定時は {base_url}/{date}.html。二重挿入はしない。

HTML は 16:9（1280x720 基準）のスライドデッキ: 表紙（全記事の画像モザイク）→ Top Pick 1記事1枚（記事画像＋出来事→影響→打ち手）→ まとめ（図解マトリクス）。
画像は newspick_images が og:image 等の URL を取得し、元 URL を hotlink（保存しない・出典名併記）。取得失敗は orb＋アイコンにフォールバック。
追加の LLM 呼び出しは無し（ポイントは Notion の要約・ビジネス活用・インパクトから抽出）。newspick_visual は VISUAL_SPECS=1 のときだけ別途利用可。
←→キー・クリック・スワイプで移動、印刷時は 1 スライド 1 ページ。JS/CSS はインライン、外部リソースなし。
"""
import datetime
import html
import logging
import os
import re
from pathlib import Path

from newspick_diagram import impact_meter
from newspick_images import fetch_media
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
background:radial-gradient(circle at 40% 40%,var(--peach),var(--lav) 55%,rgba(200,184,224,0) 72%);opacity:.3;pointer-events:none}
.slide>*{position:relative}
.top{display:flex;gap:10px;align-items:center;height:26px;flex:0 0 auto}
.badge{display:inline-block;background:var(--strong);color:var(--ink);font-size:12px;font-weight:600;letter-spacing:.96px;padding:4px 10px;border-radius:9999px}
.slide h1{margin:14px 0 0;font-family:var(--serif);font-weight:300;font-size:29.3px;line-height:1.3;letter-spacing:-.2px;color:var(--ink);flex:0 0 auto;word-break:auto-phrase;max-width:1040px}
.c{flex:1;min-height:0;margin:22px 0 76px;display:flex;flex-direction:column;justify-content:center}
.split{display:grid;grid-template-columns:736px 1fr;gap:48px;align-items:center}
.fig{display:block}
.side{display:flex;flex-direction:column;gap:30px;padding-top:6px}
.colh{font-family:var(--serif);font-weight:400;font-size:26px;line-height:1.2;color:var(--ink);border-bottom:2px solid var(--ink);padding-bottom:8px;margin:0 0 14px;display:flex;justify-content:space-between;align-items:flex-end}
.side p{margin:0;font-size:24px;line-height:1.55;color:var(--ink);word-break:auto-phrase}
.lv{display:flex;align-items:center;gap:16px;font-size:24px;font-weight:600}
.chips{display:grid;gap:8px}
.chip{background:var(--strong);color:var(--ink);font-size:18px;font-weight:500;padding:6px 12px;line-height:1.2}
.cols{display:grid;grid-template-columns:1.1fr 1fr;gap:56px;align-items:start}
.col{display:flex;flex-direction:column;gap:30px}
.col ul,.col p{margin:0;font-size:24px;line-height:1.55;color:var(--body)}
.col ul{padding-left:24px}
.col li{margin:0 0 12px}
.src{position:absolute;left:64px;right:64px;bottom:50px;font-size:13px;color:var(--muted);height:16px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.foot{position:absolute;left:64px;right:64px;bottom:14px;padding-top:7px;border-top:1px solid var(--hair);display:flex;justify-content:space-between;font-size:13px;color:var(--muted)}
.foot b{color:var(--ink);font-weight:500}
.cover{background:#fafafa;padding-top:40px}
.cover::before{right:auto;left:300px;top:-60px;width:760px;height:760px;opacity:.5;
background:radial-gradient(circle at 35% 35%,var(--mint),var(--sky) 38%,var(--lav) 62%,rgba(232,184,196,0) 74%)}
.cover .meta{font-size:13px;font-weight:600;letter-spacing:.96px;color:var(--body);margin-bottom:6px}
.cover .big{font-family:var(--serif);font-weight:300;font-size:60px;line-height:1.1;letter-spacing:-1.5px;margin:0;max-width:none}
.cover .map{margin-top:26px}
.map a{cursor:pointer;text-decoration:none}
.map a:hover rect:first-of-type{fill:#e7e5e4}
.slide table{border-collapse:collapse;width:100%;flex:0 0 auto}
.slide th{text-align:left;font-size:27px;font-weight:700;color:var(--ink);padding:0 12px 10px 0;border-bottom:2px solid var(--ink)}
.slide td{font-size:24px;line-height:1.3;color:var(--body);padding:5px 12px 5px 0;border-bottom:1px solid var(--hair);vertical-align:middle}
.slide tr:last-child td{border-bottom:0}
.slide .roomy td{padding-top:15px;padding-bottom:15px}
.slide td.n{width:56px;font-family:var(--serif);font-size:26px;color:var(--muted)}
.slide td.t{color:var(--ink);font-weight:600}
.slide td.t span{display:block;font-weight:400;font-size:20px;color:var(--body);margin-top:1px}
.slide td.k{width:250px}
.slide td.k .chip{font-size:16px;padding:3px 8px;margin:2px 4px 2px 0;display:inline-block}
.slide td.s{width:240px;font-size:18px}
.slide td.l{width:112px;font-size:18px;white-space:nowrap}
.slide td.l svg{vertical-align:middle;margin-right:8px}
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
.top .no{margin-left:auto;font-family:var(--serif);font-size:22px;color:var(--muted)}
.fg{margin:0}
.pic{position:relative;width:100%;aspect-ratio:16/9;overflow:hidden;display:flex;align-items:center;justify-content:center;
background:radial-gradient(circle at 30% 30%,var(--peach),var(--lav) 55%,var(--sky) 100%)}
.pic .ico{opacity:.55}
.pic img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;display:block;background:#fff}
.fg figcaption{margin-top:6px;font-size:14px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.flow{display:flex;align-items:stretch;gap:0}
.cd{flex:1;min-width:0;background:var(--strong);padding:16px 18px}
.cd.hi{background:var(--pill);color:#fff}
.cd .tg{display:inline-block;background:var(--ink);color:#fff;font-size:16px;font-weight:600;padding:3px 12px;margin:0 0 10px}
.cd.hi .tg{background:var(--mint);color:var(--ink)}
.cd p{margin:0;font-size:20px;line-height:1.45;word-break:auto-phrase}
.sp2{display:grid;grid-template-columns:1fr 432px;gap:36px;align-items:center}
.vf{display:flex;flex-direction:column}
.vf .cd{display:flex;gap:18px;align-items:flex-start;padding:20px 20px}
.vf .cd .tg{flex:0 0 84px;text-align:center;padding:3px 0;margin:2px 0 0}
.vf .cd p{font-size:23px}
.vf .ar{flex:0 0 auto;height:26px;justify-content:flex-start;padding-left:44px}
.vf .ar svg{transform:rotate(90deg);width:28px;height:20px}
.rc .facts{border-left:0;padding-left:0;margin-top:14px;gap:10px}
.rc .fl{flex-basis:92px}
.rc .nums b{font-size:34px}
.rc .ents .chip{font-size:19px;padding:4px 12px}
.rc .imp svg{width:120px;height:28px}
.rc .imp b{font-size:22px}
.big .cd{padding:22px 24px}
.big .cd p{font-size:24px}
.ar{flex:0 0 52px;display:flex;align-items:center;justify-content:center}
.row2{display:flex;gap:28px;align-items:center;margin-top:22px}
.row2 .fg{flex:0 0 352px}
.facts{flex:1;display:flex;flex-direction:column;gap:22px;border-left:2px solid var(--ink);padding-left:28px}
.fr{display:flex;align-items:center;gap:20px;min-height:0}
.fl{flex:0 0 96px;font-size:16px;font-weight:600;color:var(--muted)}
.nums{display:flex;gap:28px;align-items:baseline;flex-wrap:wrap}
.nums b{font-family:var(--serif);font-weight:400;font-size:46px;line-height:1;letter-spacing:-1px}
.ents{display:flex;flex-wrap:wrap;gap:8px}
.ents .chip{font-size:22px;padding:6px 14px}
.imp{display:flex;align-items:center;gap:14px}
.imp svg{width:150px;height:35px}
.imp b{font-size:26px}
.tg.k{background:var(--strong);color:var(--ink);font-size:16px;font-weight:600;padding:4px 12px}
.cgrid{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin:24px 0 76px;flex:1;min-height:0}
.cc{position:relative;display:flex;flex-direction:column;justify-content:space-between;background:rgba(255,255,255,.82);border:1px solid var(--hair);padding:14px 18px;text-decoration:none;color:var(--ink);min-height:0}
.cc .n{font-family:var(--serif);font-size:34px;line-height:1;color:var(--muted)}
.cc .h{font-size:21px;font-weight:600;line-height:1.35;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;word-break:auto-phrase}
.cc .m{display:flex;justify-content:space-between;align-items:center;font-size:14px;color:var(--muted);gap:8px}
.cc .m span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pic.sm{width:96px;aspect-ratio:16/9}
.pic.sm .ico{width:28px;height:28px}
.slide table.mx{table-layout:fixed}
.slide table.mx td,.slide table.mx th{overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.slide table.mx th{font-size:20px;padding-bottom:8px}
.slide table.mx td.t{font-size:21px}
.slide table.mx td.t span{font-size:18px;overflow:hidden;text-overflow:ellipsis}
.slide table.mx td.n{width:56px}
.slide table.mx td.k .chip{display:inline-block;max-width:100%;overflow:hidden;text-overflow:ellipsis;vertical-align:middle}
.slide td.th{width:110px;padding-right:14px}
.slide td.l{width:150px}
.slide td.k{width:190px}
.slide td.s{width:200px}
.slide td.l svg{margin-right:0}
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
addEventListener('click',function(e){var g=e.target.closest('[data-go]');if(g){e.preventDefault();show(parseInt(g.getAttribute('data-go'),10)-1);return}
if(e.target.closest('a,button'))return;go(e.clientX<innerWidth*0.3?-1:1)});
var x0=null;addEventListener('touchstart',function(e){x0=e.touches[0].clientX},{passive:true});
addEventListener('touchend',function(e){if(x0===null)return;var d=e.changedTouches[0].clientX-x0;x0=null;if(Math.abs(d)>40)go(d<0?1:-1)});
document.getElementById('prev').onclick=function(){go(-1)};document.getElementById('next').onclick=function(){go(1)};
})();
"""

SUMMARY_PER_PAGE = 6

_ICON = ('<svg class="ico" width="72" height="72" viewBox="0 0 72 72" fill="none" stroke="#0c0a09" stroke-width="3" aria-hidden="true">'
         '<rect x="12" y="10" width="48" height="52"/><path d="M22 24h28M22 34h28M22 44h16"/></svg>')


def _foot(date_str: str, n: int, total: int) -> str:
    return f'<div class="foot"><span><b>AI Top Pick</b>　{html.escape(date_str)}</span><span>{n} / {total}</span></div>'


def _cut(s: str, n: int) -> str:
    """n 字以内に収める。句読点（、）で切れる所があればそこで、無ければ … 付きで切る"""
    s = s.strip().rstrip("。")
    if len(s) <= n:
        return s
    k = s.rfind("、", 0, n)
    if k >= n * 0.5:
        return s[:k]
    return s[:n - 1] + "…"


def _first(text: str, n: int) -> str:
    ss = _sentences(text)
    return _cut(ss[0], n) if ss else ""


def _headline(title: str, n: int = 40) -> str:
    t = re.sub(r"\s+[-－–|｜]\s+[^-－–|｜]{2,24}$", "", title.strip())  # 末尾の「 - 媒体名」を除去
    return _cut(t, n)


def _media(a: dict, m: dict | None) -> tuple[str, str, str]:
    """(画像URL, 媒体名, 記事URL) — 画像取得に失敗した場合は画像URLが空"""
    m = m or {}
    return m.get("image") or "", m.get("site") or a["source"] or "記事", m.get("url") or a["url"]


def _pic(img: str, cls: str = "pic") -> str:
    """16:9 トリミングの画像枠。画像が無い/読めない場合は orb＋記事アイコン（枠の背景）にフォールバック。
    画像は元 URL を hotlink（保存・再配布しない）"""
    tag = (f'<img src="{html.escape(img, quote=True)}" alt="" referrerpolicy="no-referrer" '
           f'onerror="this.remove()">') if img else ""
    return f'<div class="{cls}">{_ICON}{tag}</div>'


_NUM = re.compile(r"(?:約|最大|累計)?\d[\d,.]*\s*(?:%|％|兆|億|万|ドル|円|倍|社|人|件|GW|MW|TB|ギガワット)")
_ENT = re.compile(r"[A-Z][A-Za-z0-9]{2,}")
_ENT_SKIP = {"CEO", "The", "NHK"}


def _facts(a: dict) -> tuple[list[str], list[str]]:
    """本文から数値（単位付き）と主要な固有名詞を抽出（API不使用）"""
    text = " ".join([a["title"], a["summary"], a["impact"]])
    nums = []
    for m in _NUM.finditer(text):
        v = m.group(0).strip()
        if v not in nums:
            nums.append(v)
    ents = []
    for m in _ENT.finditer(a["title"] + " " + a["summary"]):
        v = m.group(0)
        if v not in _ENT_SKIP and v not in ents:
            ents.append(v)
    return nums[:3], ents[:4]


def _article_slide(a: dict, m: dict | None, n: int, total: int, date_str: str) -> str:
    img, site, url = _media(a, m)
    big = not img  # 画像が無い記事は図解を大きく
    lim = 80 if big else 56
    steps = [("出来事", _first(a["summary"], lim), ""), ("影響", _first(a["impact"], lim), ""), ("打ち手", _first(a["biz"], lim), " hi")]
    arrow = ('<span class="ar"><svg width="40" height="24" viewBox="0 0 40 24" aria-hidden="true">'
             '<path d="M0 12h32M22 3l10 9-10 9" fill="none" stroke="#0c0a09" stroke-width="2.5"/></svg></span>')
    cards = arrow.join(f'<div class="cd{h}"><span class="tg">{k}</span><p>{html.escape(t)}</p></div>' for k, t, h in steps if t)
    nums, ents = _facts(a)
    level = html.escape(a["level"] or "-")
    facts = ""
    if ents:
        facts += '<div class="fr"><span class="fl">主な主体</span><div class="ents">' + "".join(f'<span class="chip">{html.escape(x)}</span>' for x in ents[:3]) + "</div></div>"
    if nums:
        facts += '<div class="fr"><span class="fl">数値</span><div class="nums">' + "".join(f"<b>{html.escape(x)}</b>" for x in nums) + "</div></div>"
    facts += f'<div class="fr"><span class="fl">インパクト</span><div class="imp">{impact_meter(a["level"])}<b>{level}</b></div></div>'
    fig = (f'<figure class="fg">{_pic(img)}<figcaption>画像: {html.escape(site)}（出典元より引用）</figcaption></figure>') if img else ""
    top = f'<div class="top"><span class="badge">{html.escape(a["cat"] or "AI NEWS")}</span><span class="no">No.{n - 1:02d}</span></div>'
    if img:
        body = (f'<div class="sp2"><div class="flow vf">{cards}</div><div class="rc">{fig}<div class="facts">{facts}</div></div></div>')
    else:
        body = f'<div class="flow big">{cards}</div><div class="row2"><div class="facts">{facts}</div></div>'
    src = "出典: " + _link(url, site) + (f"（{html.escape(a['date'])}）" if a["date"] else "")
    return (f'<section class="slide" data-kind="article">{top}<h1>{html.escape(_headline(a.get("headline") or a["title"]))}</h1>'
            f'<div class="c">{body}</div><div class="src">{src}</div>{_foot(date_str, n, total)}</section>')


def _cover(date_str: str, arts: list[dict], media: list, total: int) -> str:
    """表紙は画像なし（番号付きの見出しカード一覧）。画像は各記事スライド内のみ"""
    tiles = ""
    for i, a in enumerate(arts):
        _, site, _ = _media(a, media[i])
        tiles += (f'<a class="cc" href="#{i + 2}" data-go="{i + 2}"><span class="n">{i + 1:02d}</span>'
                  f'<span class="h">{html.escape(_headline(a.get("headline") or a["title"], 36))}</span>'
                  f'<span class="m"><span>{html.escape(_cut(a["cat"], 12))}</span><span>{html.escape(site)}</span></span></a>')
    grid = f'<div class="cgrid">{tiles}</div>' if arts else ""
    return (f'<section class="slide cover"><div class="meta">{html.escape(date_str)}　AI TOP PICK {len(arts)} 件</div>'
            f'<h1 class="big">今日のAIを1枚で</h1>{grid}{_foot(date_str, 1, total)}</section>')


def _summary_slides(arts: list[dict], media: list, first_no: int, total: int, date_str: str) -> list[str]:
    high = sum(1 for a in arts if a["level"].lower().startswith("high"))
    pages = max(1, -(-len(arts) // SUMMARY_PER_PAGE))
    per = -(-len(arts) // pages) if arts else 0  # 均等に分けて最終ページだけ極端に空くのを避ける
    chunks = [list(range(i, min(i + per, len(arts)))) for i in range(0, len(arts), per)] if arts else [[]]
    out = []
    for p, idxs in enumerate(chunks):
        rows = ""
        for i in idxs:
            a = arts[i]
            img, site, url = _media(a, media[i])
            sw = _first(a["biz"], 25)
            rows += (f'<tr><td class="n">{i + 1:02d}</td><td class="th">{_pic(img, "pic sm")}</td>'
                     f'<td class="t">{html.escape(_headline(a["title"], 21))}<span>{html.escape(sw)}</span></td>'
                     f'<td class="k"><span class="chip">{html.escape(_cut(a["cat"], 9))}</span></td>'
                     f'<td class="l">{impact_meter(a["level"])}</td>'
                     f'<td class="s">{_link(url, site)}</td></tr>')
        table = ('<table class="mx"><colgroup><col style="width:56px"><col style="width:112px"><col><col style="width:172px"><col style="width:128px"><col style="width:176px"></colgroup><tr><th>No.</th><th></th><th>出来事と打ち手</th><th>分野</th><th>インパクト</th><th>出典</th></tr>'
                 f'{rows}</table>') if idxs else '<div class="col"><p>該当する記事なし</p></div>'
        page = f"（{p + 1}/{len(chunks)}）" if len(chunks) > 1 else ""
        lead = f"本日の{len(arts)}件はいずれもインパクト High" if high == len(arts) else f"本日の{len(arts)}件のうち{high}件がインパクト High"
        title = f"{lead}{page}" if arts else "本日の Top Pick はなし"
        out.append(f'<section class="slide"><div class="top"><span class="badge">SUMMARY</span></div>'
                   f'<h1>{html.escape(title)}</h1><div class="c">{table}</div>{_foot(date_str, first_no + p, total)}</section>')
    return out


def render_deck(date_str: str, arts: list[dict], media: list) -> str:
    """arts と同じ長さの media（画像URL・媒体名。空 dict/None 可）から HTML 全体を生成"""
    media = list(media) + [None] * (len(arts) - len(media))
    n_sum = max(1, -(-len(arts) // SUMMARY_PER_PAGE))
    total = 1 + max(len(arts), 1) + n_sum
    slides = [_cover(date_str, arts, media, total)]
    for i, (a, m) in enumerate(zip(arts, media), 2):
        slides.append(_article_slide(a, m, i, total, date_str))
    if not arts:
        slides.append(f'<section class="slide"><div class="top"></div><h1>本日の Top Pick はなし</h1>'
                      f'<div class="c"><div class="col"><ul><li>該当する記事なし</li></ul></div></div>{_foot(date_str, 2, total)}</section>')
    slides += _summary_slides(arts, media, total - n_sum + 1, total, date_str)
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
