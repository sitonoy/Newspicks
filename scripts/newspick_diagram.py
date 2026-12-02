"""図解スペック → インライン SVG 文字列（標準ライブラリのみ）

色の意味づけ: before / 背景要素 = 淡グレー面（--strong）、after / 主役 = インク面（白文字）、
強調 = ミント1色のみ。塗り面に枠線は付けず、白地の要素だけ 1px の罫線を使う。角丸は使わない（スキル §5.1）。
図の文字は 17px 以上、ラベルは 1 つ 14 字目安。
"""
import html
import math
import re
import unicodedata

INK, BODY, MUTED, HAIR, STRONG, MINT, WHITE = "#0c0a09", "#4e4e4e", "#777169", "#d6d3d1", "#f0efed", "#a7e5d3", "#ffffff"
FIG_W, FIG_H = 736, 400
SERIF = 'var(--serif)'

_NO_HEAD = set("、。，．」』）〕】!?！？・ー")
_NO_TAIL = set("「『（〔【")


def _w(ch: str) -> float:
    """文字幅(em)。全角=1、半角英数=約0.58"""
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 1.0
    return 0.68 if ch.isupper() else 0.58


def text_w(s: str, size: float) -> float:
    return sum(_w(c) for c in s) * size


def _cls(ch: str) -> str:
    o = ord(ch)
    if 0x30A0 <= o <= 0x30FF or ch == "ー":
        return "K"
    if 0x3040 <= o <= 0x309F:
        return "H"
    if 0x4E00 <= o <= 0x9FFF:
        return "C"
    return "A"


def wrap(text: str, max_px: float, size: float) -> list[str]:
    """禁則・語境界つきの折り返し（英単語・カタカナ語は途中で切らない努力をする）"""
    toks = re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-+/&%$,]*|.", text)
    lines, cur, cw = [], [], 0.0
    for t in toks:
        tw = text_w(t, size)
        if cur and cw + tw > max_px and not (t in _NO_HEAD and cw + tw <= max_px + size):
            tail: list[str] = []
            if cur[-1] in _NO_TAIL:  # 開き括弧を行末に残さない
                tail = [cur.pop()]
            else:  # 文字種の境目（ひらがな→漢字 など）まで戻して折る
                for k in range(len(cur) - 1, max(len(cur) // 2, 1) - 1, -1):
                    if _cls(cur[k - 1][-1]) != _cls(cur[k][0]) and cur[k] not in _NO_HEAD:
                        tail = cur[k:]
                        cur = cur[:k]
                        break
            lines.append("".join(cur))
            cur = tail
            cw = sum(text_w(x, size) for x in cur)
        cur.append(t)
        cw += tw
    if cur:
        lines.append("".join(cur))
    return lines or [""]


def _e(s: str) -> str:
    return html.escape(s, quote=False)


def text(x: float, y: float, lines, size: float, fill: str = INK, anchor: str = "start", weight: int = 500,
         lh: float = 1.35, family: str = "", valign: str = "top") -> str:
    """複数行テキスト。y は valign=top で先頭行の上端、middle で全体の中央"""
    if isinstance(lines, str):
        lines = [lines]
    n = len(lines)
    step = size * lh
    top = y - (n * step) / 2 if valign == "middle" else y
    fam = f' font-family="{family}"' if family else ""
    out = [f'<text x="{x:.1f}" y="{top + size * 0.95:.1f}" font-size="{size}" fill="{fill}" '
           f'text-anchor="{anchor}" font-weight="{weight}"{fam}>']
    for i, ln in enumerate(lines):
        out.append(f'<tspan x="{x:.1f}" dy="{0 if i == 0 else step:.1f}">{_e(ln)}</tspan>')
    out.append("</text>")
    return "".join(out)


def _rect(x, y, w, h, fill, stroke="none") -> str:
    s = f' stroke="{stroke}" stroke-width="1"' if stroke != "none" else ""
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{fill}"{s}/>'


def _arrow(x1, y1, x2, y2, color=INK, w=2.5) -> str:
    ang = math.atan2(y2 - y1, x2 - x1)
    a = 11
    p1 = (x2 - a * math.cos(ang - 0.45), y2 - a * math.sin(ang - 0.45))
    p2 = (x2 - a * math.cos(ang + 0.45), y2 - a * math.sin(ang + 0.45))
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2 - 4 * math.cos(ang):.1f}" y2="{y2 - 4 * math.sin(ang):.1f}" '
            f'stroke="{color}" stroke-width="{w}"/>'
            f'<polygon points="{x2:.1f},{y2:.1f} {p1[0]:.1f},{p1[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}" fill="{color}"/>')


def _svg(inner: str, label: str, w: int = FIG_W, h: int = FIG_H) -> str:
    return (f'<svg class="fig" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
            f'role="img" aria-label="{html.escape(label, quote=True)}">{inner}</svg>')


# ── kind 別 ───────────────────────────────────────────────────────

def before_after(d: dict, label: str) -> str:
    pw = 300
    fs, hdr = 28, 66
    blocks = {k: [wrap(p, pw - 56 - 24, fs) for p in d[k]["points"]] for k in ("before", "after")}
    need = max(sum(len(b) * fs * 1.4 for b in bl) + 26 * (len(bl) - 1) for bl in blocks.values())
    ph = min(FIG_H, max(250, hdr + need + 56))
    y0 = (FIG_H - ph) / 2
    xs = {"before": 0, "after": FIG_W - pw}
    parts = []
    for k in ("before", "after"):
        side, x = d[k], xs[k]
        dark = k == "after"
        parts.append(_rect(x, y0, pw, ph, INK if dark else STRONG))
        parts.append(text(x + 28, y0 + 24, side["label"], 21, MINT if dark else BODY, weight=700))
        parts.append(f'<line x1="{x + 28}" x2="{x + pw - 28}" y1="{y0 + hdr - 8}" y2="{y0 + hdr - 8}" '
                     f'stroke="{"#57534e" if dark else HAIR}" stroke-width="1"/>')
        bl = blocks[k]
        total = sum(len(b) * fs * 1.4 for b in bl) + 26 * (len(bl) - 1)
        y = y0 + hdr + (ph - hdr - total) / 2
        for b in bl:
            parts.append(f'<rect x="{x + 28}" y="{y + 10:.1f}" width="9" height="9" fill="{MINT if dark else MUTED}"/>')
            parts.append(text(x + 52, y, b, fs, WHITE if dark else INK, weight=500, lh=1.4))
            y += len(b) * fs * 1.4 + 26
    cx, cy = FIG_W / 2, y0 + ph / 2
    parts.append(_arrow(pw + 26, cy, FIG_W - pw - 26, cy, INK, 3.5))
    if d.get("change"):
        lab = wrap(d["change"], 128, 20)
        h = len(lab) * 27 + 16
        parts.append(_rect(cx - 68, cy - 36 - h, 136, h, MINT))
        parts.append(text(cx, cy - 36 - h + 8, lab, 20, INK, "middle", 700, 1.35))
    return _svg("".join(parts), label)


def flow(d: dict, label: str) -> str:
    steps = d["steps"]
    n = len(steps)
    parts = []
    if n <= 3:
        gap = 64
        cw = (FIG_W - gap * (n - 1)) / n
        fs = 30 if n == 2 else 26
        hh = 78
        lines = [wrap(s["action"], cw - 44, fs) for s in steps]
        bh = max(150, max(len(x) for x in lines) * fs * 1.45 + 96)
        h = hh + bh
        y0 = (FIG_H - h) / 2
        for i, s in enumerate(steps):
            x = i * (cw + gap)
            last = i == n - 1
            parts.append(_rect(x, y0, cw, hh, INK if last else STRONG))
            parts.append(text(x + cw / 2, y0 + hh / 2, wrap(s["actor"] or f"STEP {i + 1}", cw - 24, 26)[:2], 26,
                              WHITE if last else INK, "middle", 700, 1.2, valign="middle"))
            parts.append(_rect(x, y0 + hh, cw, bh, WHITE, HAIR))
            parts.append(f'<text x="{x + 22:.1f}" y="{y0 + hh + 52}" font-size="34" fill="{MUTED}" '
                         f'font-family="{SERIF}" font-weight="300">{i + 1}</text>')
            parts.append(text(x + 22, y0 + hh + 74, lines[i], fs, INK, weight=500, lh=1.45))
            if not last:
                parts.append(_arrow(x + cw + 10, y0 + hh / 2, x + cw + gap - 10, y0 + hh / 2, INK, 3.5))
    else:
        rh, gap = 64, 20
        top = (FIG_H - (n * rh + (n - 1) * gap)) / 2
        for i, s in enumerate(steps):
            y = top + i * (rh + gap)
            last = i == n - 1
            parts.append(_rect(0, y, 190, rh, INK if last else STRONG))
            parts.append(text(95, y + rh / 2, wrap(s["actor"] or f"STEP {i + 1}", 170, 22)[:2], 22,
                              WHITE if last else INK, "middle", 700, 1.2, valign="middle"))
            parts.append(_rect(190, y, FIG_W - 190, rh, WHITE, HAIR))
            ln = wrap(s["action"], FIG_W - 190 - 36, 24)[:2]
            parts.append(text(190 + 20, y + rh / 2, ln, 24, INK, weight=500, lh=1.3, valign="middle"))
            if not last:
                parts.append(_arrow(95, y + rh + 2, 95, y + rh + gap - 1, INK, 2.5))
    return _svg("".join(parts), label)


def compare(d: dict, label: str) -> str:
    axes, items = d["axes"], d["items"]
    n = len(items)
    ax_w, gap = 200, 20
    cw = (FIG_W - ax_w - gap * n) / n
    hh = 78
    rh = 96
    total = hh + 12 + rh * len(axes)
    y_head = (FIG_H - total) / 2
    parts = []
    for j, ax in enumerate(axes):
        y = y_head + hh + 12 + j * rh
        parts.append(f'<line x1="0" x2="{FIG_W}" y1="{y:.1f}" y2="{y:.1f}" stroke="{HAIR}" stroke-width="1.5"/>')
        parts.append(text(0, y + rh / 2, wrap(ax, ax_w - 12, 22)[:3], 22, BODY, weight=700, valign="middle"))
    for i, it in enumerate(items):
        x = ax_w + gap + i * (cw + gap)
        parts.append(_rect(x, y_head, cw, hh, INK if i == 0 else STRONG))
        parts.append(text(x + cw / 2, y_head + hh / 2, wrap(it["name"], cw - 20, 28)[:2], 28,
                          WHITE if i == 0 else INK, "middle", 700, 1.2, valign="middle"))
        for j, v in enumerate(it["values"]):
            y = y_head + hh + 12 + j * rh
            parts.append(text(x + cw / 2, y + rh / 2, wrap(v, cw - 16, 26)[:3], 26, INK, "middle", 500, 1.35, valign="middle"))
    return _svg("".join(parts), label)


def hub(d: dict, label: str) -> str:
    nodes = d["nodes"]
    n = len(nodes)
    cx, cy = FIG_W / 2, FIG_H / 2
    big = n <= 3
    bw, bh = (160, 72) if big else (170, 64)
    nfs = 22 if big else 21
    rx, ry = FIG_W / 2 - bw / 2 - 4, FIG_H / 2 - bh / 2 - 6
    pts = []
    for i in range(n):
        a = math.radians(180 * i) if n == 2 else math.radians(-90 + 180 / n + i * 360 / n)
        pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
    cr = 76 if big else 80
    geo = []
    for (px, py) in pts:
        ang = math.atan2(py - cy, px - cx)
        sx, sy = cx + cr * math.cos(ang), cy + cr * math.sin(ang)
        t = min((bw / 2) / max(abs(math.cos(ang)), 1e-6), (bh / 2) / max(abs(math.sin(ang)), 1e-6))
        geo.append((sx, sy, px - t * math.cos(ang), py - t * math.sin(ang)))
    parts = [f'<line x1="{g[0]:.1f}" y1="{g[1]:.1f}" x2="{g[2]:.1f}" y2="{g[3]:.1f}" stroke="{INK}" stroke-width="2.5"/>' for g in geo]
    for (px, py), nd, (sx, sy, ex, ey) in zip(pts, nodes, geo):
        parts.append(_rect(px - bw / 2, py - bh / 2, bw, bh, WHITE, HAIR))
        parts.append(text(px, py, wrap(nd["label"], bw - 20, nfs)[:2], nfs, INK, "middle", 500, 1.2, valign="middle"))
    for nd, (sx, sy, ex, ey) in zip(nodes, geo):
        if nd["relation"]:
            mx, my = sx + (ex - sx) * 0.5, sy + (ey - sy) * 0.5
            rw = text_w(nd["relation"], 19) + 18
            parts.append(_rect(mx - rw / 2, my - 16, rw, 32, MINT))
            parts.append(text(mx, my, nd["relation"], 19, INK, "middle", 700, 1, valign="middle"))
    parts.append(f'<circle cx="{cx}" cy="{cy}" r="{cr}" fill="{INK}"/>')
    parts.append(text(cx, cy, wrap(d["center"], cr * 2 - 28, 25)[:3], 25, WHITE, "middle", 700, 1.2, valign="middle"))
    return _svg("".join(parts), label)


def timeline(d: dict, label: str) -> str:
    ev = d["events"]
    n = len(ev)
    cw = FIG_W / n
    fs = 24 if n <= 3 else 21
    lines = [wrap(e["what"], cw - 28, fs)[:5] for e in ev]
    below = max(len(x) for x in lines) * fs * 1.4
    total = 90 + 50 + below
    top = max(0, (FIG_H - total) / 2)
    ay = top + 90
    parts = [f'<line x1="0" x2="{FIG_W}" y1="{ay:.1f}" y2="{ay:.1f}" stroke="{INK}" stroke-width="3"/>']
    for i, e in enumerate(ev):
        cx = cw * i + cw / 2
        last = i == n - 1
        parts.append(text(cx, ay - 56, wrap(e["when"] or f"{i + 1}", cw - 12, 26)[:2], 26, INK, "middle", 700, 1.2, valign="middle"))
        parts.append(f'<line x1="{cx:.1f}" x2="{cx:.1f}" y1="{ay - 26:.1f}" y2="{ay - 12:.1f}" stroke="{HAIR}" stroke-width="1.5"/>')
        parts.append(f'<circle cx="{cx:.1f}" cy="{ay:.1f}" r="13" fill="{MINT if last else WHITE}" stroke="{INK}" stroke-width="3"/>')
        parts.append(text(cx, ay + 40, lines[i], fs, INK, "middle", 500, 1.4))
    return _svg("".join(parts), label)


def numbers(d: dict, label: str) -> str:
    items = d["items"]
    n = len(items)
    cw = FIG_W / n
    parts = []
    for i, it in enumerate(items):
        x = cw * i
        fs = min(120 if n == 1 else 88, (cw - 40) / max(text_w(it["value"], 1), 1))
        if i:
            parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="90" y2="{FIG_H - 90}" stroke="{HAIR}" stroke-width="1"/>')
        cx = x + cw / 2
        parts.append(f'<text x="{cx:.1f}" y="{FIG_H / 2 - 6:.1f}" font-size="{fs:.0f}" fill="{INK}" text-anchor="middle" '
                     f'font-family="{SERIF}" font-weight="300">{_e(it["value"])}</text>')
        parts.append(_rect(cx - 40, FIG_H / 2 + 14, 80, 7, MINT))
        parts.append(text(cx, FIG_H / 2 + 44, wrap(it["label"], cw - 40, 25)[:3], 25, BODY, "middle", 500, 1.4))
    return _svg("".join(parts), label)


RENDERERS = {"before_after": before_after, "flow": flow, "compare": compare, "hub": hub,
             "timeline": timeline, "numbers": numbers}


def describe(spec: dict) -> str:
    """スクリーンリーダー向けの代替テキスト"""
    d, k = spec["data"], spec["kind"]
    if k == "before_after":
        return (f'{spec["headline"]}。{d["before"]["label"]}: {"、".join(d["before"]["points"])}。'
                f'{d["after"]["label"]}: {"、".join(d["after"]["points"])}')
    if k == "flow":
        return spec["headline"] + "。" + " → ".join(f'{s["actor"]}が{s["action"]}' for s in d["steps"])
    if k == "compare":
        return spec["headline"] + "。" + "、".join(f'{i["name"]}（{"・".join(i["values"])}）' for i in d["items"])
    if k == "hub":
        return spec["headline"] + f'。{d["center"]}と' + "、".join(f'{n["label"]}（{n["relation"]}）' for n in d["nodes"])
    if k == "timeline":
        return spec["headline"] + "。" + " → ".join(f'{e["when"]} {e["what"]}' for e in d["events"])
    return spec["headline"] + "。" + "、".join(f'{i["label"]} {i["value"]}' for i in d["items"])


def figure(spec: dict) -> str:
    return RENDERERS[spec["kind"]](spec["data"], describe(spec))


# ── 小物 ──────────────────────────────────────────────────────────

def glyph(kind: str, x: float, y: float, s: float = 26, color: str = INK) -> str:
    """kind を示す線画アイコン（s×s、左上 x,y）"""
    g = f'<g transform="translate({x:.1f},{y:.1f}) scale({s / 26})" fill="none" stroke="{color}" stroke-width="2">'
    if kind == "before_after":
        g += '<rect x="1" y="6" width="8" height="14"/><rect x="17" y="6" width="8" height="14" fill="%s"/><path d="M11 13h4"/>' % color
    elif kind == "flow":
        g += '<rect x="1" y="9" width="6" height="8"/><rect x="10" y="9" width="6" height="8"/><rect x="19" y="9" width="6" height="8"/>'
    elif kind == "compare":
        g += '<path d="M3 4v18M13 4v18M23 4v18"/><path d="M3 22h20" />'
    elif kind == "hub":
        g += '<circle cx="13" cy="13" r="4" fill="%s"/><path d="M13 9V2M17 15l6 5M9 15l-6 5"/>' % color
    elif kind == "timeline":
        g += '<path d="M1 13h24"/><circle cx="6" cy="13" r="3" fill="#fff"/><circle cx="14" cy="13" r="3" fill="#fff"/><circle cx="22" cy="13" r="3" fill="%s"/>' % color
    else:
        g += '<path d="M4 22V12M11 22V5M18 22V9M25 22H1"/>'
    return g + "</g>"


KIND_LABEL = {"before_after": "変化", "flow": "連鎖", "compare": "比較", "hub": "関係", "timeline": "時系列", "numbers": "数値"}


def impact_meter(level: str) -> str:
    """インパクト 3 段メーター（SVG 断片でなく独立 SVG）"""
    lv = 3 if level.lower().startswith("high") else 2 if level.lower().startswith("med") else 1
    bars = "".join(
        f'<rect x="{i * 40}" y="{26 - (i + 1) * 8}" width="30" height="{(i + 1) * 8}" fill="{INK if i < lv else HAIR}"/>'
        for i in range(3))
    return (f'<svg width="120" height="28" viewBox="0 0 120 28" role="img" aria-label="インパクト {html.escape(level)}">'
            f'{bars}</svg>')


def cover_map(arts: list[dict], specs: list) -> str:
    """表紙の概観マップ: 記事タイル（上下2段）と登場主体ノード（中段）を線で結ぶ"""
    W, H = 1152, 440
    n = len(arts)
    top_n = (n + 1) // 2
    rows = [list(range(top_n)), list(range(top_n, n))]
    tw, th = 360, 132
    ty = [0, H - th]
    pos = {}
    parts = []
    for r, idxs in enumerate(rows):
        m = len(idxs)
        gap = (W - m * tw) / (m + 1) if m else 0
        for c, i in enumerate(idxs):
            pos[i] = (gap + c * (tw + gap), ty[r])
    # 主体ノード
    cnt: dict[str, list[int]] = {}
    for i, sp in enumerate(specs):
        for e in (sp or {}).get("entities", []):
            cnt.setdefault(e, []).append(i)
    ents = sorted(cnt.items(), key=lambda kv: (-len(kv[1]), min(kv[1])))[:7]
    ents.sort(key=lambda kv: sum(pos[i][0] for i in kv[1]) / len(kv[1]))
    mid = H / 2
    epos = {}
    if ents:
        widths = [max(104, text_w(e, 20) + 36) for e, _ in ents]
        total = sum(widths) + 22 * (len(ents) - 1)
        x = (W - total) / 2
        for (e, ids), w in zip(ents, widths):
            epos[e] = (x, w)
            x += w + 22
    for e, ids in ents:
        ex, ew = epos[e]
        for i in ids:
            px, py = pos[i]
            tx = px + tw / 2
            by = py + th if py < mid else py
            ey = mid - 22 if py < mid else mid + 22
            tx2 = min(max(tx, ex + 16), ex + ew - 16)
            parts.append(f'<line x1="{tx:.1f}" y1="{by}" x2="{tx2:.1f}" y2="{ey}" stroke="#a8a29e" stroke-width="1.5"/>')
    for e, ids in ents:
        ex, ew = epos[e]
        shared = len(ids) >= 2
        parts.append(_rect(ex, mid - 22, ew, 44, INK if shared else WHITE, "none" if shared else HAIR))
        parts.append(text(ex + ew / 2, mid, e, 20, WHITE if shared else INK, "middle", 700, 1, valign="middle"))
    for i, a in enumerate(arts):
        x, y = pos[i]
        sp = specs[i]
        head = sp["headline"] if sp else a["title"]
        kind = sp["kind"] if sp else ""
        parts.append(f'<a href="#{i + 2}" data-go="{i + 2}">')
        parts.append(_rect(x, y, tw, th, STRONG))
        parts.append(f'<text x="{x + 20:.1f}" y="{y + 40:.1f}" font-size="34" fill="{INK}" font-family="{SERIF}" '
                     f'font-weight="300">{i + 1:02d}</text>')
        if kind:
            parts.append(glyph(kind, x + tw - 20 - 30, y + 14, 30, INK))
        ln = wrap(head, tw - 40, 22)[:3]
        parts.append(text(x + 20, y + 56, ln, 22, INK, weight=500, lh=1.3))
        parts.append("</a>")
    label = "本日のTop Pick概観図。" + "。".join(f'{i + 1}. {(s["headline"] if s else a["title"])}' for i, (a, s) in enumerate(zip(arts, specs)))
    return (f'<svg class="map" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
            f'role="img" aria-label="{html.escape(label, quote=True)}">{"".join(parts)}</svg>')


def kind_icon(kind: str) -> str:
    """表・タイル用の独立 SVG アイコン（kind が無ければ空）"""
    if kind not in KIND_LABEL:
        return ""
    return (f'<svg width="30" height="30" viewBox="0 0 26 26" role="img" aria-label="{KIND_LABEL[kind]}">'
            f'{glyph(kind, 0, 0, 26, INK)}</svg>')
