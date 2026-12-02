"""Top Pick 記事の代表画像（og:image 等）の URL 取得（標準ライブラリのみ・LLM 呼び出しなし）

    from newspick_images import fetch_media
    media = fetch_media(arts)   # arts と同じ長さの list[dict]
    # 各要素: {"image": URL|None, "url": 解決済み記事URL, "site": 媒体名}

- 画像そのものは保存しない。HTML 側で元 URL を hotlink する（出典名を必ず併記）。
- 失敗（タイムアウト・403・画像なし等）は image=None。例外は投げない（呼び出し側は orb フォールバック）。
- GoogleアラートのリダイレクトURL（google.com/url?...&url=実URL）は実URLへ解く。
- 権利者から要請があった場合は scripts/image_blocklist.txt に該当ドメインを1行追記すると、そのドメインの画像表示を外す。
- 環境変数 NEWSPICK_IMAGES=0 で画像取得を全停止。
"""
import logging
import os
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urljoin, urlparse
from urllib.request import Request, urlopen

log = logging.getLogger("newspick")

UA = "Mozilla/5.0 (compatible; NewspickBot/1.0; +https://sitonoy.github.io/Newspicks/)"
TIMEOUT = 12
MAX_HTML = 800_000
BLOCKLIST = Path(__file__).with_name("image_blocklist.txt")

KNOWN_SITES = {
    "theverge.com": "The Verge", "ft.com": "Financial Times", "nhk.or.jp": "NHK World",
    "aljazeera.com": "Al Jazeera", "forbesjapan.com": "Forbes JAPAN", "gizmodo.com": "Gizmodo",
    "techcrunch.com": "TechCrunch", "reuters.com": "Reuters", "bloomberg.com": "Bloomberg",
    "wired.com": "WIRED", "nikkei.com": "日本経済新聞", "arstechnica.com": "Ars Technica",
}
_BAD_IMG = re.compile(r"(logo|favicon|sprite|icon|avatar|pixel|tracking|1x1|blank|placeholder|spacer|badge)", re.I)


def _blocked(host: str) -> bool:
    try:
        words = [w.strip().lower() for w in BLOCKLIST.read_text(encoding="utf-8").splitlines()
                 if w.strip() and not w.startswith("#")]
    except OSError:
        return False
    return any(w in host.lower() for w in words)


def resolve_url(url: str) -> str:
    """Google アラートのリダイレクト URL から実 URL を取り出す（通信なし）"""
    p = urlparse(url)
    if p.netloc.endswith("google.com") and p.path == "/url":
        q = parse_qs(p.query)
        for k in ("url", "q"):
            if q.get(k) and q[k][0].startswith(("http://", "https://")):
                return q[k][0]
    return url


def site_name(url: str, og_site: str = "", fallback: str = "") -> str:
    host = (urlparse(url).hostname or "").lower()
    for dom, name in KNOWN_SITES.items():
        if host == dom or host.endswith("." + dom):
            return name
    if og_site:
        return og_site.strip()[:30]
    if fallback and not fallback.startswith("Google"):
        return fallback
    return host.removeprefix("www.")


class _Meta(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.og = {}
        self.imgs = []  # (src, width)

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key in ("og:image", "og:image:url", "og:image:secure_url", "twitter:image", "twitter:image:src",
                       "og:image:width", "og:site_name") and a.get("content"):
                self.og.setdefault(key, a["content"].strip())
        elif tag == "link" and a.get("rel", "").lower() == "image_src" and a.get("href"):
            self.og.setdefault("image_src", a["href"].strip())
        elif tag == "img" and a.get("src"):
            w = a.get("width", "")
            self.imgs.append((a["src"].strip(), int(w) if w.isdigit() else 0))


def _get(url: str, method: str = "GET", limit: int = MAX_HTML):
    req = Request(url, method=method, headers={"User-Agent": UA, "Accept": "text/html,image/*;q=0.8,*/*;q=0.5",
                                               "Accept-Language": "ja,en;q=0.8"})
    with urlopen(req, timeout=TIMEOUT) as r:
        body = r.read(limit) if method == "GET" else b""
        return r.geturl(), r.headers, body


def _image_ok(url: str) -> bool:
    """HEAD で Content-Type が image/* か確認（HEAD 非対応サーバーは通す）。極小画像は除外"""
    try:
        _, h, _ = _get(url, "HEAD")
    except HTTPError as e:
        return e.code in (403, 405, 501)  # HEAD 拒否は判定不能なので通す（表示側 onerror で保険）
    except Exception:  # noqa: BLE001
        return False
    ct = (h.get("Content-Type") or "").lower()
    if ct and not ct.startswith("image/"):
        return False
    ln = h.get("Content-Length")
    return not (ln and ln.isdigit() and int(ln) < 4000)  # 4KB 未満はロゴ/トラッキングの疑い


def _pick(meta: _Meta, base: str) -> str | None:
    cands = [meta.og.get(k) for k in ("og:image", "og:image:url", "og:image:secure_url", "twitter:image",
                                      "twitter:image:src", "image_src")]
    cands += [s for s, w in meta.imgs if (w == 0 or w >= 400) and not _BAD_IMG.search(s) and not s.startswith("data:")][:3]
    for c in cands:
        if not c:
            continue
        u = urljoin(base, c)
        if not u.startswith(("http://", "https://")):
            continue
        if _image_ok(u):
            return u
    return None


def fetch_one(url: str, source: str = "") -> dict:
    real = resolve_url(url)
    out = {"image": None, "url": real, "site": site_name(real, "", source)}
    host = urlparse(real).hostname or ""
    if not real.startswith(("http://", "https://")) or _blocked(host):
        return out
    try:
        final, headers, body = _get(real)
        final = resolve_url(final)
        cs = headers.get_content_charset() or "utf-8"
        m = _Meta()
        m.feed(body.decode(cs, errors="replace"))
        out["url"] = final
        out["site"] = site_name(final, m.og.get("og:site_name", ""), source)
        if not _blocked(urlparse(final).hostname or ""):
            out["image"] = _pick(m, final)
    except Exception as e:  # noqa: BLE001
        log.warning("画像取得失敗 %s: %s", real[:80], e)
    return out


def fetch_media(arts: list[dict]) -> list[dict]:
    if os.environ.get("NEWSPICK_IMAGES", "1") == "0":
        return [{"image": None, "url": resolve_url(a.get("url", "")), "site": site_name(resolve_url(a.get("url", "")), "", a.get("source", ""))}
                for a in arts]
    res = [fetch_one(a.get("url", ""), a.get("source", "")) for a in arts]
    log.info("画像取得: %d/%d 件", sum(1 for r in res if r["image"]), len(arts))
    return res
