"""Top Pick 記事の図解スペック生成（Gemini 1回のバッチ呼び出し、標準ライブラリのみ）

    from newspick_visual import generate_specs
    specs = generate_specs(arts)   # arts: [{"title","summary","biz","impact",...}] → 同じ長さの list[dict | None]

【既定OFF】環境変数 VISUAL_SPECS=1 のときだけ動作（それ以外は全件 None で API を呼ばない）。
失敗（キー未設定・API失敗・JSON不正）は None を返し、呼び出し側は簡易レイアウトにフォールバックする（例外は投げない）。
スペック: {headline, kind, data, so_what, key_terms, entities}。kind は
before_after / flow / compare / hub / timeline / numbers。値は _clean_* で長さ・件数を制限する。
"""
import json
import logging
import os
import time
from urllib.request import Request, urlopen

log = logging.getLogger("newspick")

KINDS = ("before_after", "flow", "compare", "hub", "timeline", "numbers")
_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

_PROMPT = """あなたはコンサルティングファームの図解ライターです。以下のAIニュース記事ごとに、「何がどうなったか」を1枚の図で伝えるための構造化データを作ります。

## ルール
- 記事の内容に書かれている事実のみを使う。記事に無い数字・固有名詞・日付を作らない。
- 素材は各記事の title・summary・business(ビジネス活用)・impact の全文。要約だけでなく含意の部分からも、図の要素（登場主体・因果・変化）を拾う。
- 要素数は内容が許す範囲で下限まで埋める（flow は3〜5段、hub は3〜6ノード、before_after の points は各2〜3、timeline は3〜5件、compare は2〜3主体）。2要素しか取れないなら kind を before_after に変える。
- 曖昧・情報が薄いときは kind を flow か before_after にする。
- compare の items は先頭を記事の主役にする。
- 記事ごとに最も内容に合う kind を選ぶ。全記事を同じ kind にしない（内容が許す範囲で）。
- 図の中の文字は短く。ラベルは14字以内、points / what / action は18字以内を目安にする。
- 文末に「。」を付けない。

## kind の選び方とdata
- before_after: 状態の変化（従来→新）。data={"before":{"label":"従来","points":[最大3]},"after":{"label":"今後","points":[最大3]},"change":"短い動詞句(12字以内)"}
- flow: 誰が何をして次に何が起きるかの連鎖。data={"steps":[{"actor":"主体(10字以内)","action":"行為(18字以内)"}, 最大5]}
- compare: 複数の主体を同じ軸で比較。data={"axes":["軸1","軸2"(最大3)],"items":[{"name":"主体","values":["軸ごとの値(12字以内)"]}, 最大3]} values の数は axes と同じにする。
- hub: 中心の主体と関係先。data={"center":"中心(10字以内)","nodes":[{"label":"相手(10字以内)","relation":"関係(8字以内)"}, 最大6]}
- timeline: 時系列。data={"events":[{"when":"時点(8字以内)","what":"出来事(16字以内)"}, 最大5]}
- numbers: 記事中に実際にある数値が主役。data={"items":[{"value":"数値(記事の表記のまま)","label":"何の数値か(14字以内)"}, 最大3]}

## 出力（JSONのみ。入力と同じ順・同じ件数の配列）
[{"index":0,"headline":"誰が何をした、を30字以内の一文","kind":"...","data":{...},"so_what":"ビジネス上の含意を1文(40字以内)","key_terms":["最大3語"],"entities":["記事の主要な企業・組織名 最大3(正式名でなく短い通称)"]}]

## 記事
{articles}
"""


def _s(v, n: int) -> str:
    return str(v if v is not None else "").strip().rstrip("。")[:n]


def _list(v) -> list:
    return v if isinstance(v, list) else []


def _clean_data(kind: str, d) -> dict | None:
    if not isinstance(d, dict):
        return None
    if kind == "before_after":
        out = {}
        for k in ("before", "after"):
            side = d.get(k)
            if not isinstance(side, dict):
                return None
            pts = [_s(p, 22) for p in _list(side.get("points")) if _s(p, 22)][:3]
            if not pts:
                return None
            out[k] = {"label": _s(side.get("label"), 8) or ("従来" if k == "before" else "今後"), "points": pts}
        out["change"] = _s(d.get("change"), 14)
        return out
    if kind == "flow":
        steps = [{"actor": _s(x.get("actor"), 10), "action": _s(x.get("action"), 22)}
                 for x in _list(d.get("steps")) if isinstance(x, dict) and _s(x.get("action"), 22)][:5]
        return {"steps": steps} if len(steps) >= 2 else None
    if kind == "compare":
        axes = [_s(a, 10) for a in _list(d.get("axes")) if _s(a, 10)][:3]
        items = []
        for it in _list(d.get("items")):
            if isinstance(it, dict) and _s(it.get("name"), 12):
                vals = [_s(v, 14) for v in _list(it.get("values"))][:len(axes)]
                vals += ["-"] * (len(axes) - len(vals))
                items.append({"name": _s(it.get("name"), 12), "values": vals})
        items = items[:3]
        return {"axes": axes, "items": items} if axes and len(items) >= 2 else None
    if kind == "hub":
        nodes = [{"label": _s(x.get("label"), 12), "relation": _s(x.get("relation"), 10)}
                 for x in _list(d.get("nodes")) if isinstance(x, dict) and _s(x.get("label"), 12)][:6]
        center = _s(d.get("center"), 12)
        return {"center": center, "nodes": nodes} if center and len(nodes) >= 2 else None
    if kind == "timeline":
        ev = [{"when": _s(x.get("when"), 10), "what": _s(x.get("what"), 20)}
              for x in _list(d.get("events")) if isinstance(x, dict) and _s(x.get("what"), 20)][:5]
        return {"events": ev} if len(ev) >= 2 else None
    if kind == "numbers":
        it = [{"value": _s(x.get("value"), 12), "label": _s(x.get("label"), 16)}
              for x in _list(d.get("items")) if isinstance(x, dict) and _s(x.get("value"), 12)][:3]
        return {"items": it} if it else None
    return None


def _clean_spec(raw) -> dict | None:
    if not isinstance(raw, dict) or raw.get("kind") not in KINDS:
        return None
    data = _clean_data(raw["kind"], raw.get("data"))
    headline = _s(raw.get("headline"), 40)
    if not data or not headline:
        return None
    return {
        "headline": headline, "kind": raw["kind"], "data": data,
        "so_what": _s(raw.get("so_what"), 60),
        "key_terms": [_s(t, 16) for t in _list(raw.get("key_terms")) if _s(t, 16)][:3],
        "entities": [_s(t, 12) for t in _list(raw.get("entities")) if _s(t, 12)][:3],
    }


def _call(prompt: str, api_key: str, model: str) -> list | None:
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 16384,
                             "responseMimeType": "application/json",
                             "thinkingConfig": {"thinkingLevel": "minimal"}},
    }).encode()
    req = Request(f"{_BASE}/{model}:generateContent", data=body, method="POST",
                  headers={"Content-Type": "application/json", "x-goog-api-key": api_key})
    with urlopen(req, timeout=90) as r:
        resp = json.loads(r.read())
    text = resp["candidates"][0]["content"]["parts"][0]["text"].strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    out = json.loads(text)
    if isinstance(out, dict):  # {"articles":[...]} 形式も許容
        out = next((v for v in out.values() if isinstance(v, list)), None)
    return out if isinstance(out, list) else None


def generate_specs(arts: list[dict], api_key: str = "", model: str = "") -> list[dict | None]:
    """記事ごとの図解スペック。バッチ1回＋失敗時1回再試行。失敗は全件 None（呼び出し側が簡易レイアウトに落とす）"""
    none = [None] * len(arts)
    api_key = api_key or os.environ.get("GEMINI_API_KEY", "").strip()
    model = model or os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    if os.environ.get("VISUAL_SPECS") != "1":  # 既定OFF: 追加の LLM 呼び出しをしない
        return none
    if not arts or not api_key:
        return none
    payload = json.dumps(
        [{"index": i, "title": a["title"], "summary": a["summary"], "business": a["biz"], "impact": a["impact"]}
         for i, a in enumerate(arts)], ensure_ascii=False, indent=1)
    prompt = _PROMPT.replace("{articles}", payload)
    for attempt in (1, 2):
        try:
            raw = _call(prompt, api_key, model)
            if raw is None:
                raise ValueError("JSON が配列でない")
            specs: list[dict | None] = [None] * len(arts)
            for pos, item in enumerate(raw):
                idx = item.get("index", pos) if isinstance(item, dict) else pos
                if isinstance(idx, int) and 0 <= idx < len(arts):
                    specs[idx] = _clean_spec(item)
                    if specs[idx] is None:
                        log.warning("図解スペック不正(index=%s): %s", idx, json.dumps(item, ensure_ascii=False)[:300])
            ok = sum(s is not None for s in specs)
            log.info("図解スペック生成: %d/%d 件", ok, len(arts))
            if ok == 0:
                raise ValueError("有効なスペックが0件")
            return specs
        except Exception as e:  # noqa: BLE001
            log.warning("図解スペック生成 失敗 (%d/2): %s", attempt, e)
            if attempt == 1:
                time.sleep(5)
    return none
