"""リコール情報のページ（/recall/、BACKLOG 0recall）。data/recalls.json（scripts/recall_fetch.py が作る）から作る。

- /recall/：区分へのリンクと新着（対応開始日の新しい順）
- /recall/<区分>/：区分ごとの一覧（新しい順、PER_PAGE 件ずつ。2 ページ目からは /recall/<区分>/2/）
- /recall/battery/：モバイルバッテリーのリコール（題名・商品名・対象の特定情報に「モバイルバッテリー」があるもの。1 件も無ければ作らない）
- 1 件ごとのページは作らない（detail_pages を参照）

書き方の決まり：公式の案内に書いてあること以外は書かない。「対象外」「安全」「おすすめ」「人気」とは書かない。
連絡先の電話番号・メールアドレスは出さない（scrub_contacts で省く）。
出典（消費者庁リコール情報サイト）と、プライスログが加工したことを全ページに書く（公共データ利用規約 第1.0版）。
"""
from __future__ import annotations

import json
import re

from .common import DATA_DIR
from .design import e

RECALLS_JSON = DATA_DIR / "recalls.json"
TOP = "recall"
PER_PAGE = 100       # 区分のページの 1 ページの件数（HTML が重くなりすぎないように）
NEW_ROWS = 30        # /recall/ の新着の件数
MIN_INDEX = 3        # これより少ない区分のページは noindex,follow にし、サイトマップに入れない
SEARCH_MAX = 3000    # サイト内検索に入れる件数（新しい順）。search/data.json が重くなりすぎないように
SOURCE_URL = "https://www.recall.caa.go.jp/"

# 消費者庁リコール情報サイトの 10 区分（/result/index.php?category=1〜10 の順）→ URL の名前。ここに無い区分は other に入れる
CATEGORIES = [
    ("食料品", "food"), ("家電製品", "kaden"), ("住居品", "house"), ("文具・娯楽用品", "stationery"), ("光熱水品", "utility"),
    ("被服品", "wear"), ("保健衛生品", "health"), ("車両・乗り物", "vehicle"), ("建物・設備", "building"), ("その他（特集など）", "other"),
]
SLUG = dict(CATEGORIES)
LABEL = {s: c for c, s in CATEGORIES} | {"other": "その他"}
BATTERY = ("battery", "モバイルバッテリー")

# 連絡先の電話番号・メールアドレス（対応方法・対象の特定情報の本文に入っていることがある）。scripts/recall_fetch.py も保存の前に使う
_DASH = r"[-‐‑–—―−－ー]"
_PHONE = re.compile(
    r"(?<![\d.])(?:"
    rf"[(（]0\d{{1,4}}[)）]\s?\d{{1,4}}{_DASH}\d{{3,4}}"            # （0776）52-6711
    rf"|0\d{{1,4}}{_DASH}\d{{1,4}}{_DASH}\d{{3,4}}"                  # 088-841-5611・0120-544-404
    rf"|0\d{{1,4}}[(（]\d{{1,4}}[)）]\d{{3,4}}"                      # 03(1234)5678
    rf"|0(?:120|800|570){_DASH}?\d{{3}}{_DASH}?\d{{3}}"               # 0120-339456・0120339456
    r"|0\d{9,10}"                                                    # 0312345678
    r")(?![\d])")
_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
OMIT = "（省略。公式の案内に記載）"


def scrub_contacts(s: str) -> str:
    """本文の電話番号・メールアドレスを OMIT に置き換える"""
    return _MAIL.sub(OMIT, _PHONE.sub(OMIT, s or ""))


def load(path=RECALLS_JSON) -> dict | None:
    """data/recalls.json。無い・読めない・形が違うときは None（ページを作らない。ほかのページの生成は止めない）"""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        rs = [r for r in d["recalls"] if isinstance(r, dict) and r.get("rcl") and r.get("url")]
    except Exception:
        return None
    if not rs:
        return None
    rs.sort(key=lambda r: (str(r.get("start_date", "")), str(r["rcl"])), reverse=True)
    return {"updated": str(d.get("updated", "")), "recalls": rs}


def slug_of(r: dict) -> str:
    return SLUG.get(r.get("category", ""), "other")


def is_battery(r: dict) -> bool:
    return any(BATTERY[1] in str(r.get(k, "")) for k in ("title", "product", "target_info"))


def _main_title(r: dict) -> str:
    """題名の末尾の「 - 返金／回収」（対応方法）は、別の行に書くので除く"""
    t, a = str(r.get("title", "")), str(r.get("action", ""))
    return t[: -len(" - " + a)] if a and t.endswith(" - " + a) else t


def _text(s: str) -> str:
    return e(scrub_contacts(str(s).strip())).replace("\n", "<br>")


def _few(xs: list, n: int, width: int = 140) -> str:
    """型番・JAN の短い表示。多い・長いときは途中で切る（全部は「詳細」の対象の特定情報にある）"""
    xs = [str(x).strip() for x in xs if str(x).strip()]
    t = "、".join(xs[:n])
    cut = len(xs) > n or len(t) > width
    if len(t) > width:
        t = t[:width]
        t = t[:t.rfind("、")] if "、" in t[width // 2:] else t
    return e(t) + ("…（全部は下の詳細に）" if cut else "")


def source_line(updated: str) -> str:
    return (f'<p class="muted small">出典：消費者庁リコール情報サイト（<a href="{SOURCE_URL}" target="_blank" rel="noopener">{SOURCE_URL}</a>）'
            f'の情報をもとにプライスログが加工して作成。取得日 {e(updated)}。</p>')


def row(r: dict, cat_link: str = "") -> str:
    """1 件の枠（値下がり履歴と同じ .deal の枠）。cat_link は区分のページへのリンク（/recall/ の新着など、区分が混ざる一覧で出す）"""
    title, product = _main_title(r), str(r.get("product", "")).strip()
    lines = [f'<b>{e(title)}</b>']
    if product and product not in title:
        lines.append(f"商品名：{e(product)}")
    if r.get("reason"):
        lines.append(f"理由：{e(r['reason'])}")
    if r.get("action"):
        lines.append(f"対応方法：{e(r['action'])}")
    if r.get("models"):
        lines.append(f'<span class="small">型番など：{_few(r["models"], 6)}</span>')
    if r.get("jan"):
        lines.append(f'<span class="small">JAN：{_few(r["jan"], 8)}</span>')
    lines.append(f'<a href="{e(r["url"])}" target="_blank" rel="noopener">公式の案内（消費者庁リコール情報サイト）›</a>')
    more = ""
    if r.get("target_info"):
        more += f'<p><b class="small">対象の特定情報</b><br><span class="small">{_text(r["target_info"])}</span></p>'
    if r.get("action_detail"):
        more += f'<p><b class="small">対応方法の詳細</b><br><span class="small">{_text(r["action_detail"])}</span></p>'
    refs = [u for u in r.get("references", []) if re.match(r"https?://", str(u))]
    if refs:
        more += ('<p><b class="small">参照情報</b><br>' + "<br>".join(
            f'<a class="small" href="{e(u)}" target="_blank" rel="noopener">{e(u)}</a>' for u in refs) + '</p>')
    more = f'<details><summary class="small">対象の特定情報・対応方法の詳細</summary>{more}</details>' if more else ""
    meta = f'対応開始日 {e(r.get("start_date", ""))}' + (f' ・ {cat_link}' if cat_link else "")
    return f'<div class="deal" id="r{e(r["rcl"])}"><span class="muted small">{meta}</span><br>' + "<br>".join(lines) + more + '</div>'


def _anchor_paths(groups: dict) -> dict:
    """管理番号 → その行がある区分のページのパス（ルートから、#r… つき）"""
    out = {}
    for sl, rs in groups.items():
        for i, r in enumerate(rs):
            p = i // PER_PAGE + 1
            out.setdefault(r["rcl"], f'{TOP}/{sl}/' + (f"{p}/" if p > 1 else "") + f'#r{r["rcl"]}')
    return out


def detail_pages(conf, data, write, updated) -> list[str]:
    """1 件ごとのページ（/recall/<管理番号>/）を作る場所。いまは作らない。

    作るのは、そのリコールがプライスログの商品と一致した（config.json の recall_confirmed など、人が公式の案内で確かめたもの）か、
    メーカー公式が名前を出した後継機種・同じ仕様以上の置き換えの商品を示せるリコールだけ（BACKLOG 0recall「見せ方」(c)）。
    公式の内容を書き写すだけのページは作らない。返り値はサイトマップに入れるパス
    """
    return []


def build(conf, write, updated: str, data: dict | None = None) -> dict | None:
    """リコールのページを書く。返り値 {"urls": サイトマップに入れるパス, "mod": {パス: 最終更新日}, "search": 検索の行}。
    データが無ければ None（何も書かない）"""
    from .site import page
    data = data if data is not None else load()
    if not data:
        return None
    rs, got = data["recalls"], data["updated"]
    groups: dict = {}
    for r in rs:
        groups.setdefault(slug_of(r), []).append(r)
    bat = [r for r in rs if is_battery(r)]
    order = [s for _, s in CATEGORIES if s in groups]
    if bat:
        groups[BATTERY[0]] = bat
    paths = _anchor_paths({s: groups[s] for s in order})
    # モバイルバッテリーの行は区分のページにも載っている。検索のリンク先は区分のページのほう
    label = dict(LABEL, **{BATTERY[0]: BATTERY[1]})
    urls, mod, search = [f"{TOP}/"], {f"{TOP}/": max(str(r.get("fetched", got)) for r in rs)}, []
    src = source_line(got)
    check = "お手元の品が対象かどうかは、型番・ロット・期限などを各行の「公式の案内」で確かめてください。"

    # 区分のページ（とモバイルバッテリー）
    for sl in order + ([BATTERY[0]] if bat else []):
        xs, name = groups[sl], label[sl]
        pages = [xs[i:i + PER_PAGE] for i in range(0, len(xs), PER_PAGE)]
        thin = len(xs) < MIN_INDEX
        for p, chunk in enumerate(pages, 1):
            path = f"{TOP}/{sl}/" + (f"{p}/" if p > 1 else "")
            depth = path.count("/")
            r_ = "../" * depth
            pager = ""
            if len(pages) > 1:
                pager = ('<nav class="subtoc" aria-label="ページ">' + "".join(
                    f'<a href="{r_}{TOP}/{sl}/{"" if q == 1 else f"{q}/"}index.html"' + (' aria-current="page"' if q == p else "") + f'>{q}ページ目</a>'
                    for q in range(1, len(pages) + 1)) + '</nav>')
            what = "モバイルバッテリー（題名・商品名・対象の特定情報に「モバイルバッテリー」とあるもの）" if sl == BATTERY[0] else f"区分「{name}」"
            first, last = (p - 1) * PER_PAGE + 1, (p - 1) * PER_PAGE + len(chunk)
            body = (f'<h1>{e(name)}のリコール情報' + (f"（{p}ページ目）" if p > 1 else "") + '</h1>'
                    f'<p>消費者庁リコール情報サイトに載った{e(what)}のリコール{len(xs)}件を、対応開始日の新しい順に載せています'
                    + (f"（このページは{first}〜{last}件目）" if len(pages) > 1 else "") + f'。{e(check)}</p>'
                    + pager + "".join(row(r) for r in chunk) + pager
                    + f'<p class="small"><a href="{r_}{TOP}/index.html">リコール情報の一覧へ ›</a></p>' + src)
            title = f"{name}のリコール情報の一覧（対応開始日の新しい順）" + (f"{p}ページ目" if p > 1 else "")
            desc = (f"{name}のリコール情報{len(xs)}件を対応開始日の新しい順に掲載。リコールの理由・対応方法・型番・JANと、"
                    "消費者庁リコール情報サイトの公式の案内へのリンクを載せています。")
            crumbs = [("リコール情報", f"{TOP}/"), (name, f"{TOP}/{sl}/")] + ([(f"{p}ページ目", path)] if p > 1 else [])
            write(f"{path}index.html", page(conf, title, body, depth, desc, updated, crumbs, noindex=thin))
            if not thin:
                urls.append(path)
                mod[path] = max(str(r.get("fetched", got)) for r in chunk)
        search.append({"t": f"{name}のリコール情報", "u": f"{TOP}/{sl}/", "c": "リコール", "s": f"{len(xs)}件", "o": 1})

    # /recall/
    cards = "".join(f'<a class="card subtile" href="{sl}/index.html"><h3>{e(label[sl])}</h3><p class="muted small">{len(groups[sl])}件</p></a>'
                    for sl in order + ([BATTERY[0]] if bat else []))
    dates = [str(r.get("start_date", "")) for r in rs if r.get("start_date")]
    span = f"（対応開始日 {e(min(dates))}〜{e(max(dates))}）" if dates else ""
    body = ('<h1>リコール情報の一覧（家電・食品・車など）</h1>'
            f'<p>消費者庁リコール情報サイトから毎日集めたリコール情報を、区分ごとと新着順に並べています。{e(check)}</p>'
            f'<p class="muted small">いまは{len(rs)}件{span}を載せています。</p>'
            f'<h2>区分から探す</h2><div class="cards">{cards}</div>'
            f'<h2>新着（対応開始日の新しい順）</h2>'
            + "".join(row(r, f'<a href="{slug_of(r)}/index.html">{e(label[slug_of(r)])}</a>') for r in rs[:NEW_ROWS])
            + (f'<p class="small">それより前のものは、上の区分のページに載せています。</p>' if len(rs) > NEW_ROWS else "")
            + src)
    desc = (f"消費者庁リコール情報サイトから毎日集めたリコール情報{len(rs)}件を、食料品・家電製品・車両など区分ごとと新着順に掲載。"
            "理由・対応方法・型番・JANと公式の案内へのリンク付き。")
    write(f"{TOP}/index.html", page(conf, "リコール情報の新着と区分別の一覧（家電・食品・車など）", body, 1, desc, updated, [("リコール情報", f"{TOP}/")]))
    search.insert(0, {"t": "リコール情報の一覧", "u": f"{TOP}/", "c": "リコール", "s": "消費者庁リコール情報サイトの新着と区分別の一覧",
                      "x": "リコール 回収 返金 交換 消費者庁", "o": 0})

    # サイト内検索：1 件ごとに、その行（区分のページの #r<管理番号>）へ。商品名・型番・JAN でも探せるようにする
    for r in rs[:SEARCH_MAX]:
        words = [str(r.get("product", ""))] + [str(x) for x in r.get("models", [])[:20]] + [str(x) for x in r.get("model_codes", [])[:20]] \
            + [str(x) for x in r.get("jan", [])[:20]]
        search.append({"t": _main_title(r)[:80], "u": paths[r["rcl"]], "c": "リコール",
                       "s": f'{label[slug_of(r)]}・対応開始日 {r.get("start_date", "")}・{r.get("action", "")}',
                       "x": " ".join(dict.fromkeys(w for w in words if w.strip()))[:600], "o": 4})

    urls += detail_pages(conf, data, write, updated)
    return {"urls": urls, "mod": mod, "search": search}
