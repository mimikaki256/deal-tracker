"""静的ブログの生成（site/ に出力）"""
import hashlib
import html
import json
import math
import os
import re
import shutil
import statistics
import urllib.parse
from collections import Counter
from datetime import datetime, timedelta

from . import design
from . import db as dbm
from . import picks as picksm
from .capsules import CORP_ONLY_RE, _around, _pc, _per100, _qty, _rakuten
from .common import OPEN_BRACKETS, SITE_DIR, close_cut, open_brackets, rakuten_impression, rakuten_link, shop_html
from .deals import price_stats, verdict
from .specs import capacity_label, kind as spec_kind, kind_name, name_ok, unit_fmt, unit_price
from .uses import USES, use_match
from .xpost import shorten_name

e = html.escape


def _css_ver() -> str:
    return hashlib.sha1(CSS.encode()).hexdigest()[:8]


def slug(item_code: str) -> str:
    return hashlib.sha1(item_code.encode()).hexdigest()[:12]


def yen(v) -> str:
    return f"{int(round(v)):,}円" if v is not None else "-"


# ---------------------------------------------------------------- chart
def chart_svg(rows, w=680, h=220, dec=0) -> str:
    if len(rows) < 2:
        return '<p class="muted">価格推移グラフは2日分以上のデータが貯まると表示されます。</p>'
    pad_l, pad_r, pad_t, pad_b = 64, 16, 16, 28
    prices = [r["min_price"] for r in rows]
    lo, hi = min(prices), max(prices)
    if lo == hi:
        lo, hi = lo * 0.95, hi * 1.05
    span = hi - lo
    lo, hi = lo - span * 0.08, hi + span * 0.08
    n = len(rows)
    x = lambda i: pad_l + (w - pad_l - pad_r) * i / (n - 1)
    y = lambda p: pad_t + (h - pad_t - pad_b) * (1 - (p - lo) / (hi - lo))
    pts = " ".join(f"{x(i):.1f},{y(p):.1f}" for i, p in enumerate(prices))
    area = f"{x(0):.1f},{h - pad_b} " + pts + f" {x(n - 1):.1f},{h - pad_b}"
    imin = prices.index(min(prices))
    grid = ""
    for k in range(4):
        gp = lo + (hi - lo) * k / 3
        gy = y(gp)
        grid += (f'<line x1="{pad_l}" x2="{w - pad_r}" y1="{gy:.1f}" y2="{gy:.1f}" class="grid"/>'
                 f'<text x="{pad_l - 6}" y="{gy + 4:.1f}" class="ax" text-anchor="end">{gp:,.{dec}f}</text>')
    return f"""<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="価格推移">
{grid}
<polygon points="{area}" class="area"/>
<polyline points="{pts}" class="line"/>
<circle cx="{x(imin):.1f}" cy="{y(prices[imin]):.1f}" r="4" class="lowdot"/>
<circle cx="{x(n - 1):.1f}" cy="{y(prices[-1]):.1f}" r="4" class="curdot"/>
<text x="{pad_l}" y="{h - 8}" class="ax">{rows[0]['date'][5:]}</text>
<text x="{w - pad_r}" y="{h - 8}" class="ax" text-anchor="end">{rows[-1]['date'][5:]}</text>
</svg>"""


def chart_figure(rows, h=220, dec=0, cap="") -> str:
    """推移のグラフ。狭い画面（600px 以下）は幅 360 で描いた図に替える（幅 680 の図を縮めると軸の数字が 5px ほどになり読めない）。
    切り替えの CSS は .diagram の中だけに効く。cap は図の説明（HTML）"""
    if len(rows) < 2:
        return chart_svg(rows)
    pc, sp = (chart_svg(rows, w=w, h=hh, dec=dec).replace('class="chart"', f'class="chart {c}"', 1)
              for w, hh, c in ((680, h, "chart-pc"), (360, min(h, 180), "chart-sp")))
    return f'<figure class="diagram">{pc}{sp}{f"<figcaption>{cap}</figcaption>" if cap else ""}</figure>'


# ---------------------------------------------------------------- layout
def groups(conf) -> list[dict]:
    """大分類（config.json の groups の順）と、それに属するカテゴリ（cats）・カタログ（catalogs）

    カテゴリ・カタログは group（大分類 ID）を書くだけで、ナビ・大分類ページ・トップ・サイトマップに入る
    """
    from .capsules import load_catalogs
    ids = {g["id"] for g in conf.get("groups", [])}
    stray = [c["id"] for c in conf["categories"] + load_catalogs(conf) if c.get("group") not in ids]
    if stray:
        raise ValueError(f"group が未設定・不明なカテゴリ／カタログ: {stray}")
    # 大分類に sections（小見出し）があるときは、その大分類のカテゴリ・カタログに section の指定を必須にする
    secs = {g["id"]: {s["id"] for s in g["sections"]} for g in conf.get("groups", []) if g.get("sections")}
    if "model" in secs.get("kaden", ()):
        raise ValueError("家電の section の id に model は使えません（/kaden/model/ は型番ごとのページ）")
    stray = [c["id"] for c in conf["categories"] + load_catalogs(conf)
             if c["group"] in secs and c.get("section") not in secs[c["group"]]]
    if stray:
        raise ValueError(f"section が未設定・不明なカテゴリ／カタログ: {stray}")
    # カテゴリ（/<id>/）・カタログ（/<dir>/）・大分類・固定ページの URL が重なると、あとから書いたページで上書きされる
    tops = ([c["id"] for c in conf["categories"]] + [cg["dir"] for cg in load_catalogs(conf)]
            + [g["id"] for g in conf.get("groups", [])]
            + [x["id"] for x in conf.get("cross_pages", [])]
            + ["about", "assets", "deals", "guide", "item", "maker", "menu", "netsuper", "operator", "privacy", "ranking", "recall", "search", "taiou", "use", "weekly"])
    dup = sorted(t for t, n in Counter(tops).items() if n > 1)  # list.count だと全ページで数百万回になる（BACKLOG 0next (7)）
    if dup:
        raise ValueError(f"URL（最上位のフォルダ）が重なるカテゴリ／カタログ: {dup}")
    return [{**g, "cats": [c for c in conf["categories"] if c["group"] == g["id"]],
             "catalogs": [cg for cg in load_catalogs(conf) if cg["group"] == g["id"]]}
            for g in conf.get("groups", [])]


_NAV: dict = {}  # id(conf) → (conf, フッターの大分類 [(id, nav)])。全ページで groups() の確かめを繰り返さない


def _nav_groups(conf) -> list[tuple]:
    """フッターに並べる大分類（groups(conf) の id と nav）。同じ conf なら 1 回だけ計算する"""
    hit = _NAV.get(id(conf))
    if not hit or hit[0] is not conf:
        hit = _NAV[id(conf)] = (conf, [(g["id"], g["nav"]) for g in groups(conf)])
    return hit[1]


def group_crumb(conf, gid) -> tuple:
    """パンくずの大分類の段（名前, ルートからのパス）"""
    g = next(g for g in conf["groups"] if g["id"] == gid)
    return (g["name"], f"{g['id']}/")


def group_trail(conf, x) -> list[tuple]:
    """カテゴリ／カタログ x の、パンくずの大分類〜中分類の段

    大分類に sections（中分類）があれば「大分類 › 中分類（/<大分類>/<中分類>/）」、なければ大分類だけ
    """
    g = next(g for g in conf["groups"] if g["id"] == x["group"])
    s = next((s for s in g.get("sections", []) if s["id"] == x.get("section")), None)
    return [group_crumb(conf, g["id"])] + ([(s["name"], f"{g['id']}/{s['id']}/")] if s else [])


def _crumbs(conf, trail, r) -> tuple[str, str]:
    """パンくず（表示用の HTML, BreadcrumbList の JSON-LD）

    trail は [(名前, ルートからのパス "ssd/" など), ...]。先頭のホームは自動で付け、最後の段が今のページ
    """
    if not trail:
        return "", ""
    steps = [("ホーム", "")] + list(trail)
    links = [f'<a href="{r}{path}index.html">{e(name)}</a>' for name, path in steps[:-1]]
    vis = f'<nav class="crumb" aria-label="パンくずリスト">{" › ".join(links)} › <span aria-current="page">{e(steps[-1][0])}</span></nav>\n'
    base = conf["site"].get("base_url", "").rstrip("/")
    if not base:
        return vis, ""
    ld = {"@context": "https://schema.org", "@type": "BreadcrumbList",
          "itemListElement": [{"@type": "ListItem", "position": i, "name": name, "item": f"{base}/{path}"}
                              for i, (name, path) in enumerate(steps, 1)]}
    js = json.dumps(ld, ensure_ascii=False).replace("</", "<\\/")
    return vis, f'<script type="application/ld+json">{js}</script>\n'


ITEM_NOINDEX = True  # 商品ページ（/item/）はすべて noindex,follow にし、サイトマップに入れない（BACKLOG 0ads (1)。ページ・リンクは残す）
THIN_DAYS = 3  # 価格の記録がこの日数未満の商品ページは noindex（BACKLOG 9）


# 文字の形（Google Fonts）の CSS は圧縮しても約 90KB あり、普通に読み込むとページの表示がそれを待つ。印刷用として読み込み、届いたら全体に使う（待たずに表示する）
_FONT = "https://fonts.googleapis.com/css2?family=Zen+Kaku+Gothic+New:wght@400;700;900&amp;display=swap"
FONT = (f'<link rel="stylesheet" href="{_FONT}" media="print" onload="this.media=\'all\'">'
        f'<noscript><link rel="stylesheet" href="{_FONT}"></noscript>')


def page(conf, title, body, depth, desc=None, updated="", crumbs=None, noindex=False, band="", ld=None):
    """ld は、そのページの構造化データ（JSON-LD。パンくずとは別のもの）。canonical と SNS 用の情報は、書き出すとき（_write）に URL から付ける"""
    r = "../" * depth
    site = conf["site"]
    crumb_html, crumb_ld = _crumbs(conf, crumbs, r)
    cats = "".join(f'<a href="{r}{i}/index.html">{e(n)}</a>' for i, n in _nav_groups(conf))
    # 検索結果で商品名が切れないように、サイトの紹介文（site.title）はトップだけに出し、ほかはサイト名だけを付ける（BACKLOG 0seo）
    full_title = f"{title} | {site.get('name', site['title'])}" if title != site["title"] else title
    return f"""<!DOCTYPE html>
<html lang="ja"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(full_title)}</title>
<meta name="description" content="{e(desc or site['description'])}">{'<meta name="robots" content="noindex,follow">' if noindex else ''}
<link rel="icon" href="{r}favicon.ico" sizes="32x32"><link rel="icon" href="{r}assets/favicon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="{r}apple-touch-icon.png">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
{FONT}
<link rel="stylesheet" href="{r}assets/style.css?v={CSS_VER}">
{crumb_ld}{json_ld(ld)}{site.get('head_html', '')}{f'<meta name="google-adsense-account" content="{e(site["adsense_client"])}">' if site.get("adsense_client") else ''}
</head><body>
<header><div class="wrap">
<a class="logo" href="{r}index.html">{design.LOGO}{e(site.get('name', site['title']))}</a>
<a class="mbtn" href="{r}menu/index.html" data-src="{r}assets/menu.json?v={MENU_V}"><svg viewBox="0 0 18 18" aria-hidden="true"><path d="M2 4h14M2 9h14M2 14h14" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>種類からさがす</a>
<form class="hs" action="{r}search/index.html" method="get" role="search"><input name="q" type="search" placeholder="商品名・味・型番で探す" aria-label="サイト内検索"><button type="submit">検索</button></form>
</div></header>
<div class="pr wrap">PR：当サイトはアフィリエイト広告（バリューコマース{"・Amazonアソシエイト" if site.get("amazon_tag") else ""}{"・もしもアフィリエイト" if site.get("moshimo_rakuten_id") else ""}等）を利用しています。</div>
<main class="wrap">
{crumb_html}{body}
</main>
{band}<footer><div class="wrap">
<p class="fnav">{cats}<a href="{r}deals/index.html">値下がり履歴</a><a href="{r}ranking/index.html">ランキング</a><a href="{r}use/index.html">用途別の最安値</a><a href="{r}weekly/index.html">週次まとめ</a><a href="{r}guide/index.html">選び方ガイド</a>{f'<a href="{r}recall/index.html">リコール情報</a>' if _SITE.get("recall_on") else ""}<a href="{r}search/index.html">検索</a><a href="{r}menu/index.html">種類からさがす</a></p>
<p>価格・在庫は取得時点のものです（このページの更新：{e(updated)}）。購入前に必ず販売ページで最新の価格・送料をご確認ください。<a href="{r}about/data/index.html">価格の取り方とデータの決まり</a></p>
<p>当サイトは商品を実際に購入・使用したレビューではなく、公開されている価格・スペック情報を自動で集計しています。</p>
{f'<p><b>Amazonのアソシエイトとして、{e(site.get("name", site["title"]))}は適格販売により収入を得ています。</b></p>' if site.get("amazon_tag") else ""}
<p><a href="{r}about/index.html">このサイトについて</a> ・ <a href="{r}about/data/index.html">価格の取り方</a> ・ <a href="{r}policy/index.html">運営方針</a> ・ <a href="{r}operator/index.html">運営者情報</a> ・ <a href="{r}privacy/index.html">プライバシーポリシー</a> ・ <a href="{r}disclaimer/index.html">免責事項</a> ・ {f'<a href="{r}contact/index.html">お問い合わせ</a> ・ ' if site.get("contact_endpoint") else ""}<a href="https://webservice.rakuten.co.jp/" target="_blank" rel="noopener">Supported by Rakuten Developers</a> ・ <a href="https://developer.yahoo.co.jp/sitemap/" target="_blank" rel="noopener">Webサービス by Yahoo! JAPAN</a></p>
</div></footer>
{site.get('footer_html', '')}{rakuten_impression(conf, body)}
{SWIPE_JS}{TOC_JS}<script src="{r}assets/menu.js?v={design.MENU_VER}" defer></script>
</body></html>"""


def item_list(conf, name: str, xs, n: int = 10):
    """一覧ページの ItemList（JSON-LD）：単価の安い順の商品ページ n 件（URL と名前だけ。評価・レビューは付けない。BACKLOG 0aim）。
    noindex の商品ページ（記録が少ない・同じ出品の重複）は入れない"""
    if ITEM_NOINDEX:  # 商品ページはすべて noindex（BACKLOG 0ads (1)）。noindex のページを ItemList に入れない
        return None
    base = conf["site"].get("base_url", "").rstrip("/")
    ys = sorted([x for x in xs if x["up"] and not x.get("thin")], key=lambda x: x["up"])[:n]
    if not base or len(ys) < 2:
        return None
    return {"@context": "https://schema.org", "@type": "ItemList", "name": name, "itemListOrder": "https://schema.org/ItemListOrderAscending",
            "numberOfItems": len(ys),
            "itemListElement": [{"@type": "ListItem", "position": i, "url": f"{base}/item/{slug(x['it']['item_code'])}/",
                                 "name": shorten_name(x["it"]["name"], 80)} for i, x in enumerate(ys, 1)]}


def json_ld(d) -> str:
    return f'<script type="application/ld+json">{json.dumps(d, ensure_ascii=False).replace("</", "<" + chr(92) + "/")}</script>\n' if d else ""


def zones(*blocks) -> str:
    """まとまり（見出しと中身）を、白の帯と地の色の帯が交互になる全幅の帯で囲む（BACKLOG 0e (a)）。空のまとまりは飛ばす"""
    bs = [b for b in blocks if b]
    return "".join(f'<section class="zone{" alt" if i % 2 else ""}">{b}</section>' for i, b in enumerate(bs))


# トップの下の濃い帯（BACKLOG 0e (a)）。サイトの仕組みの事実だけを書く
HOW_BAND = ('<section class="band"><div class="wrap"><h2>プライスログのしくみ</h2><ol>'
            '<li><span class="st">STEP 1</span><b>価格を毎日記録</b><p>Yahoo!ショッピングの出品の価格を毎日取得して記録しています。</p></li>'
            '<li><span class="st">STEP 2</span><b>1本・1GBあたりに換算</b><p>入り数・容量で割り、セット品やサイズ違いも同じ単位で比べられるようにしています。</p></li>'
            '<li><span class="st">STEP 3</span><b>最安と推移を表示</b><p>単位あたりの最安値と、その価格の移り変わりを表示しています。</p></li>'
            '</ol></div></section>')


def buy_button(item, label=None):
    label = label or ("Yahoo!ショッピングで見る" if item["item_code"].startswith("yahoo:") else "楽天市場で見る")
    return (f'<a class="buy" href="{e(item["affiliate_url"])}" target="_blank" '
            f'rel="sponsored noopener">{label} ›</a>')


def _pic(url, size):
    """画像の URL から写真（無いときは同じ大きさの空き枠）"""
    if url:
        return f'<img src="{e(url)}" alt="" width="{size}" height="{size}" loading="lazy" decoding="async">'
    return f'<div class="noimg" style="width:{size}px;height:{size}px"></div>'


# スマホなどで表が画面からはみ出すとき、表の上に「横にスライドすると価格が見られます」と出す（はみ出さない表には出さない）
SWIPE_JS = r"""<script>(function(){function f(){[].forEach.call(document.querySelectorAll(".tablewrap"),function(w){
var h=w.previousElementSibling,need=w.scrollWidth>w.clientWidth+4,has=h&&h.className==="swipehint";
if(need&&!has){var p=document.createElement("p");p.className="swipehint";p.textContent="← 横にスライドすると価格が見られます →";w.parentNode.insertBefore(p,w)}
else if(!need&&has){h.remove()}})}f();addEventListener("resize",f)})();</script>"""


# 目次のある長いページで、目次が画面の上に隠れたら右下に「目次」ボタンを出す
TOC_JS = r"""<script>(function(){var t=document.querySelector("#toc,.subtoc,.guide .toc");if(!t)return;if(!t.id)t.id="toc";
var b=document.createElement("a");b.className="totoc";b.href="#"+t.id;b.textContent="↑ 目次";b.hidden=true;document.body.appendChild(b);
function f(){b.hidden=!(t.offsetHeight&&t.getBoundingClientRect().bottom<0&&document.documentElement.scrollHeight>innerHeight*3)}
addEventListener("scroll",f,{passive:true});addEventListener("resize",f);f()})();</script>"""


def thumb(item, depth, size=72, main=False):
    """商品の写真。main=True はページの主役の写真（すぐ読み込み、商品名を alt に入れる）。一覧の写真は横に商品名があるので alt は空"""
    if item["image_url"]:
        return (f'<img src="{e(item["image_url"])}" alt="{e(shorten_name(item["name"], 60)) if main else ""}" width="{size}" height="{size}"'
                f'{"" if main else chr(32) + "loading=" + chr(34) + "lazy" + chr(34)}>')
    return f'<div class="noimg" style="width:{size}px;height:{size}px"></div>'


# ---------------------------------------------------------------- build
def page_writer(conf, heads=None):
    """build() がページを書く関数（上のほうに、該当する選び方ガイドと目次を出す）。scripts/build_catalogs.py からも使う"""
    heads = _guide_heads() if heads is None else heads
    kin, skin = _form_kin(conf), _sub_kin(conf)
    return lambda rel, html_: _write(rel, _with_toc(rel, _with_guides(heads, rel, html_, kin, skin), {c["id"] for c in conf["categories"]}).replace(design.LEAD, ""))


def build(con, conf, today: str, updated: str) -> int:
    from . import models
    _LATE.clear()
    _LATE.update({MENU_V: None, models.DATA_V: None})
    _PENDING.clear()
    _DIRS.clear()
    _NAV.clear()
    if SITE_DIR.exists():
        shutil.rmtree(SITE_DIR)
    (SITE_DIR / "assets").mkdir(parents=True)
    (SITE_DIR / "assets" / "style.css").write_text(CSS, encoding="utf-8")
    (SITE_DIR / "assets" / "favicon.svg").write_text(design.FAVICON, encoding="utf-8")
    (SITE_DIR / "assets" / "menu.js").write_text(design.MENU_JS, encoding="utf-8")
    static = SITE_DIR.parent / "static"  # Search Console の確認ファイルなど、そのままルートに置くもの
    if static.is_dir():
        for f in static.iterdir():
            if f.is_file():
                shutil.copy2(f, SITE_DIR / f.name)
    _SITE.update(conf["site"])
    window = conf["deals"]["window_days"]
    since = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=conf["site"]["show_days"])).strftime("%Y-%m-%d")
    cats = {c["id"]: c for c in conf["categories"]}

    items = con.execute("SELECT * FROM items WHERE substr(last_seen,1,10) >= ?", (since,)).fetchall()
    enriched = []
    for it in items:
        cat = cats.get(it["category"])
        if not cat or not name_ok(cat, it["name"]):  # 除外語を後から足したとき、記録済みの出品もすぐ外す
            continue
        if CORP_ONLY_RE.search(it["name"]):  # 「※法人専用品※」など個人が買えない出品（カタログと同じ判定。「法人向け」は残す）
            continue
        st = price_stats(con, it["item_code"], today, window, include_today=True)  # 今日も含める
        enriched.append({
            "it": it, "cat": cat,
            "up": unit_price(cat["metric"], it["last_price"], it["capacity_gb"], it["mah"]),
            "kind": spec_kind(cat, it["name"]),
            "low30": st["min"] if st else None,
            "verdict": verdict(con, it["item_code"], today, window),
        })

    heads = _guide_heads()
    write = page_writer(conf, heads)
    count = 0

    # リコール情報（/recall/。BACKLOG 0recall）。data/recalls.json が無い・壊れているときはページを作らず、フッターのリンクも出さない。
    # フッターのリンクの有無を決めるため、ほかのページより先に作る
    from . import recall as recallm
    rc = recallm.load()
    _SITE["recall_on"] = bool(rc)
    try:
        recall_made = recallm.build(conf, write, updated, rc, con=con) if rc else None
    except Exception as x:  # リコールのページの失敗で、ほかのページの生成を止めない
        print(f"[recall] リコールのページを作れなかった（作らずに続ける）: {type(x).__name__}: {x}")
        shutil.rmtree(SITE_DIR / recallm.TOP, ignore_errors=True)
        recall_made = None
    _SITE["recall_on"] = bool(recall_made)

    # 商品ページ
    names = [item_title(x["it"]["name"]) for x in enriched]
    same = {n for n, c in Counter(names).items() if c > 1}  # 同じ商品を別の店が売っているもの。title に店の名前を足して区別する
    titles = _item_titles(enriched, same)
    twins: dict = {}  # 同じ店が同じ商品名で出している出品（商品コードだけ違う）。1 つだけ検索に出し、残りは noindex にする
    for x in enriched:
        twins.setdefault((x["it"]["shop"], x["it"]["name"]), []).append(x)
    hidden = set()
    for xs in twins.values():
        if len(xs) > 1:
            since90 = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=90)).strftime("%Y-%m-%d")
            xs = sorted(xs, key=lambda x: (-len(dbm.history(con, x["it"]["item_code"], since90)), x["it"]["last_price"], x["it"]["item_code"]))
            hidden |= {x["it"]["item_code"] for x in xs[1:]}
    h1s: dict = {}  # 商品名（80 字まで）が同じページ。h1 に、店の名前か、title に添えた区別の語（容量・色・型番）を足して分ける
    for x in enriched:
        h1s.setdefault(shorten_name(x["it"]["name"], 80), []).append(x)

    def h1_mark(x):
        xs = h1s[shorten_name(x["it"]["name"], 80)]
        if len(xs) < 2:
            return ""
        m = re.search(r"（([^（）]*)）$", titles[x["it"]["item_code"]])
        shop = x["it"]["shop"]
        t = shop if sum(p["it"]["shop"] == shop for p in xs) == 1 else m.group(1) if m else ""
        return f'<span class="muted small">（{e(t)}）</span>' if t else ""
    peers: dict = {}  # 同じカテゴリ・種類・容量の出品（単価の安い順）
    for x in sorted([x for x in enriched if x["up"]], key=lambda x: x["up"]):
        peers.setdefault(_peer_key(x), []).append(x)
    models: dict = {}  # 同じ型番・同じ容量の出品（安い順）
    for x in sorted(enriched, key=lambda x: x["it"]["last_price"]):
        if x["it"]["item_code"] not in hidden:
            models.setdefault(same_item_key(x["it"]), []).append(x)
    for x in enriched:
        x["rows"] = dbm.history(con, x["it"]["item_code"],
                                (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=90)).strftime("%Y-%m-%d"))
        x["thin"] = len(x["rows"]) < THIN_DAYS or x["it"]["item_code"] in hidden  # 記録が少ない商品ページは、データがたまるまで検索結果に出さない（サイトマップからも外す）
        x["rel"] = _same_model_html(x, models) + (_peers_html(x, peers) or _near_size_html(x, enriched))
    close = _few_linked(enriched)
    for x in enriched:
        it, cat = x["it"], x["cat"]
        rows = x["rows"]
        st = price_stats(con, it["item_code"], today, 90, include_today=True)
        vlabel, vcls = x["verdict"]
        specs = [({"w": "出力（商品名より）", "disc": "容量×枚数（商品名より）", "cell": "容量×本数（商品名より）"}.get(cat["metric"], "容量"), capacity_label(it["capacity_gb"], it["mah"], cat["metric"]))]
        if it["speed"]:
            specs.append(("速度（商品名より）", f"最大 {it['speed']:,}MB/s"))
        if it["watts"] and cat["metric"] != "w":
            specs.append(("出力（商品名より）", f"最大 {it['watts']:g}W"))
        specs += [("ショップ", it["shop"]), ("送料", "送料込" if it["postage_included"] else "送料別")]
        if TORI_RE.search(it["name"]):
            specs.append(("お届け", "取り寄せ（出品名の取り寄せ・納期の記載より。届くまで日数がかかる場合があります）"))
        specs += [
                  ("レビュー", f"★{it['review_avg']:.2f}（{it['review_count']:,}件）")]
        spec_html = "".join(f"<tr><th>{e(k)}</th><td>{e(str(v))}</td></tr>" for k, v in specs)
        stats_html = ""
        if st:
            stats_html = (f'<div class="stats"><div><span>現在</span><b>{yen(it["last_price"])}</b></div>'
                          f'<div><span>90日最安</span><b>{yen(st["min"])}</b></div>'
                          f'<div><span>90日中央値</span><b>{yen(st["median"])}</b></div>'
                          f'<div><span>90日最高</span><b>{yen(max(st["max"], it["last_price"]))}</b></div></div>')
        body = f"""
<article class="item">
<div class="itemhead">{thumb(it, 2, 120, main=True)}<div>
<h1>{e(shorten_name(it['name'], 80))}{h1_mark(x)}</h1>
<p class="price">{yen(it['last_price'])} <span class="unit">{f"{unit_fmt(x['up'])}{cat['unit_label']}" if x['up'] else ""}</span></p>
<p class="muted small">{e(it["shop"])}・{"送料込" if it["postage_included"] else "送料別"}{"・" + design.when([it["last_seen"]]) if design.when([it["last_seen"]]) else ""}</p>
<p><span class="badge {vcls}">{e(vlabel)}</span></p>
{buy_button(it)}
{_amazon_item(conf, it)}
</div></div>
<h2>価格推移（最大90日・日ごとの最安値）</h2>
{chart_figure(rows)}
{stats_html}
<h2>スペック</h2>
<table class="spec">{spec_html}</table>
<p class="muted small">商品名: {e(it['name'])}</p>
<p class="muted small">※ スペックは商品名から自動抽出したものです。正確な仕様は販売ページでご確認ください。</p>
{x["rel"]}{_close_html(x, close.get(it["item_code"], []))}
</article>"""
        write(f"item/{slug(it['item_code'])}/index.html",
              page(conf, titles[it["item_code"]] + " 最安値・価格推移", body, 2,
                   _item_desc(x, st, len(rows), today, titles[it["item_code"]]), updated,
                   [*group_trail(conf, cat), (cat["name"], f"{cat['id']}/"),
                    *[(k["short"], f"{cat['id']}/{k['id']}/") for k in cat.get("kinds", []) if k["id"] == x["kind"]],
                    (shorten_name(it["name"], 40), f"item/{slug(it['item_code'])}/")], noindex=ITEM_NOINDEX or x["thin"],
                   ld={"@context": "https://schema.org", "@type": "Product", "name": shorten_name(it["name"], 80),
                       **({"image": it["image_url"]} if it["image_url"] else {}),
                       "description": _item_desc(x, st, len(rows), today, titles[it["item_code"]]),
                       # プライスログは売り手ではないので Offer（販売者のリスティングの対象）ではなく AggregateOffer で出す（2026-12-20）
                       "offers": {"@type": "AggregateOffer", "lowPrice": it["last_price"], "highPrice": it["last_price"],
                                  "offerCount": 1, "priceCurrency": "JPY"}}))
        x["changed"] = changed_on([(h["date"], h["min_price"]) for h in rows])
        count += 1

    # カテゴリページ（用途別のページを先に作り、カテゴリページの「用途で選ぶ」から出したページだけへリンクする）
    uses = _uses(conf, cats, enriched, write, updated)
    for cat in conf["categories"]:
        xs = [x for x in enriched if x["cat"]["id"] == cat["id"]]
        if cat.get("kinds"):
            _kind_pages(con, conf, cat, xs, today, updated, write, uses)
            continue
        sections = _grouped_tables(xs, cat, 1, conf=conf)
        if not sections:
            sections = '<p class="muted">まだデータがありません。</p>'
        trend = _cat_trend(con, cat, today)
        body = (f'{design.tag(design.genre(cat), "../")}<h1>{e(cat["name"])} 価格比較・最安値</h1>{_answer(con, cat, xs, today, 1)}{design.LEAD}{_price_guide(cat, [("", xs)], today)}'
                f'<p>{e(cat["name"])}を{_dim(cat)}ごとに、'
                f'<b>{e(cat["unit_label"])}</b>が安い順に並べています（順位は各区分の中での順位です）。価格は自動で毎日更新されます。</p>{_picks_html(conf, cat, "all", xs, 1)}{sections}'
                f'{trend}{_use_links(cat, uses)}')
        write(f"{cat['id']}/index.html",
              page(conf, f"{cat['name']} 最安値{'と価格推移' if trend else 'ランキング'}｜{_per1(cat)}あたりの価格を毎日比較", body, 1,
                   f"{cat['name']}の価格を{_dim(cat)}別に比較。{_price_desc(cat, xs, today)}{cat['unit_label']}で本当に安い商品がわかります。{TREND_DESC if trend else ''}", updated,
                   [*group_trail(conf, cat), (cat["name"], f"{cat['id']}/")],
                   ld=item_list(conf, f"{cat['name']}（単価の安い順）", xs)))

    # 値下がり履歴
    deal_rows = con.execute(
        """SELECT d.*, i.name, i.category, i.capacity_gb, i.mah, i.image_url, i.affiliate_url
           FROM deals d JOIN items i USING(item_code) ORDER BY d.ts DESC LIMIT 100""").fetchall()
    paged = {x["it"]["item_code"] for x in enriched}  # ページのある商品（今は追跡していない商品の値下がりは、名前だけ出す）
    write("deals/index.html", page(conf, "値下がり・最安値の履歴（SSD・microSDなどのガジェット）", "<h1>値下がり・最安値の履歴</h1>" + _deal_list(dedup_cheapest(deal_rows), cats, 1, paged), 1,
                                   "SSD・HDD・USBメモリ・microSD・SDカード・モバイルバッテリー・ポータブル電源・USB充電器・録画用ブルーレイの値下がり検知履歴。", updated,
                                   [("値下がり履歴", "deals/")]))

    weekly = _weekly(con, conf, cats, deal_rows, write, updated, paged)
    from . import capsules, makers, models, netsuper
    _cross_units(conf, capsules.load_catalogs(conf))
    # 今日のデータがあるカタログが 2 つ未満の比較ページは作られない（_cross）ので、カタログのページからリンクしない
    live = {cg["id"] for cg in capsules.load_catalogs(conf) if capsules._current(con, cg["id"], today)}
    conf["_live"] = live  # カタログのページから、同じ種類のほかのシリーズへリンクするときに使う（capsules._related）
    for x in conf.get("cross_pages", []):
        x["_off"] = sum(c in live for c in x["catalogs"]) < 2
    catalogs = []  # (カタログ, 商品ごとのまとめ)。データがあるものだけ
    for cg in capsules.load_catalogs(conf):
        summ = capsules.build_pages(con, conf, cg, today, updated, write)
        if summ:
            catalogs.append((cg, summ))
    taiou = _taiou(conf, catalogs, write, updated)
    model_urls = models.build_model_pages(conf, catalogs, write, updated)
    cross = _cross(conf, catalogs, write, updated)
    bundle = netsuper.build(conf, catalogs, write, updated)  # まとめて届く店で買えるもの（載せる出品が無ければ作らない）
    maker_urls = makers.build(conf, catalogs, write, updated)  # メーカー別のページ（makers.py）

    # 選び方ガイド（articles/*.html。先頭に <!-- title: ... --> と <!-- desc: ... --> を書く）
    guides = []
    adir = SITE_DIR.parent / "articles"
    if adir.is_dir():
        for f in sorted(adir.glob("*.html")):
            raw = f.read_text(encoding="utf-8")
            mt, md = re.search(r"<!--\s*title:\s*(.*?)\s*-->", raw), re.search(r"<!--\s*desc:\s*(.*?)\s*-->", raw)
            mdt = re.search(r"<!--\s*date:\s*(.*?)\s*-->", raw)
            if not mt:
                continue
            body_html = re.sub(r"<!--.*?-->", "", raw, flags=re.S).strip()
            h2s = re.findall(r"<h2>(.*?)</h2>", body_html, flags=re.S)
            toc = ""
            if len(h2s) >= 4:
                cnt = iter(range(1, 100))
                body_html = re.sub(r"<h2>", lambda m: f'<h2 id="s{next(cnt)}">', body_html)
                toc = '<div class="toc"><b>目次</b><ol>' + "".join(f'<li><a href="#s{k}">{re.sub(r"<[^>]+>", "", h)}</a></li>' for k, h in enumerate(h2s, 1)) + '</ol></div>'
                body_html = body_html.replace('<h2 id="s1">', toc + '<h2 id="s1">', 1)
            mtag = re.search(r"<!--\s*tag:\s*(.*?)\s*-->", raw)
            gtag, gemo, gcat = _guide_kind(f.stem, mtag.group(1) if mtag else "")
            gups = sorted([x for x in enriched if x["cat"]["id"] == gcat and x["up"] and x["it"]["image_url"]], key=lambda x: x["up"])
            gimg = gups[0]["it"]["image_url"] if gups else ""
            # 0h：記事の先頭に <!-- img: カタログ id --> があれば、そのカタログでいちばん安い（写真のある）商品の写真を使う
            mimg = re.search(r"<!--\s*img:\s*(.*?)\s*-->", raw)
            if mimg:
                csumm = next((summ for cg, summ in catalogs if cg["id"] == mimg.group(1)), [])
                cpic = sorted([x for x in csumm if x.get("img")], key=lambda x: x["box"]["per_cup"])
                if cpic:
                    gimg = cpic[0]["img"]
            g = {"slug": f.stem, "title": mt.group(1), "desc": md.group(1) if md else "", "date": mdt.group(1) if mdt else "",
                 "tag": gtag, "emoji": gemo, "img": gimg}
            guides.append(g)
            write(f"guide/{g['slug']}/index.html",
                  page(conf, g["title"],
                       f'<div class="gwrap"><article class="guide">{body_html}<p class="muted small">公開日: {e(g["date"])}</p></article>'
                       f'{_guide_side(heads, g, toc, cats.get(gcat))}</div>', 2, g["desc"], updated,
                       [("選び方ガイド", "guide/"), (g["title"], f"guide/{g['slug']}/")]))
    guides.sort(key=lambda x: (x["date"], x["slug"]), reverse=True)  # 新しい順
    guide_tags = [(t, n, [g for g in guides if g["tag"] == t]) for t, n in GUIDE_TAGS.items()]
    guide_tags = [x for x in guide_tags if x[2]]
    if guides:
        gbody = ('<h1>選び方ガイド</h1><p>スペックの見方や、単価で比べるときの考え方をまとめています。分類ごとに新しい順に並べています。</p>'
                 + (('<p class="subtoc">' + "".join(f'<a href="#{t}">{e(n)}（{len(lst)}）</a>' for t, n, lst in guide_tags) + '</p>')
                    if len(guide_tags) > 1 else "")
                 + "".join(f'<h2 id="{t}" class="subh">{e(n)}</h2><div class="gcards">{"".join(_guide_card(g) for g in lst)}</div>'
                           for t, n, lst in guide_tags))
        gnames = "・".join(n for t, n, _ in guide_tags if t != "howto")  # title・description に出す分類（買い方は商品の種類ではないので外す）
        write("guide/index.html", page(conf, f"選び方ガイド一覧｜{gnames}のスペックと単価の見方", gbody, 1,
                                       f"SSD・モバイルバッテリー・乾電池・洗剤・コーヒー・家電の消耗品などの選び方ガイド{len(guides)}本の一覧。規格・スペックの見方と、容量や入り数が違う商品を単価で比べる方法を、分類ごとに探せます。", updated,
                                       [("選び方ガイド", "guide/")]))

    recent = dedup_cheapest([d for d in deal_rows if d["date"] >= since])  # 店違いの同じ商品は、いちばん安い 1 件だけ
    caps_by_id = {cg["id"]: caps for cg, caps in catalogs}

    def group_cards(g, pre, section=None):
        return ("".join(_cat_card(cat, enriched, pre) for cat in g["cats"] if section in (None, cat.get("section")))
                + "".join(_catalog_card(cg, caps_by_id[cg["id"]], pre) for cg in g["catalogs"]
                          if cg["id"] in caps_by_id and section in (None, cg.get("section"))))

    def sec_subs(g, s):
        """中分類の中の小さなまとまり（config の sections[].subs。例：コーヒー／水・お茶・炭酸水）。
        どれにも入っていないものは最後に「その他」としてまとめる"""
        items = [("cat", c) for c in g["cats"] if c.get("section") == s["id"]] + \
                [("cg", cg) for cg in g["catalogs"] if cg.get("section") == s["id"] and cg["id"] in caps_by_id]
        out, used = [], set()
        for sub in s.get("subs", []):
            got = sorted([x for x in items if x[1]["id"] in sub["ids"]], key=lambda x: sub["ids"].index(x[1]["id"]))
            used |= {x[1]["id"] for x in got}
            if got:
                out.append((sub, got))
        rest = [x for x in items if x[1]["id"] not in used]
        if rest:
            out.append(({"id": "other", "name": "その他" if out else s["name"]}, rest))
        return out

    def sub_cards(lst, pre):
        return "".join(_cat_card(o, enriched, pre) if k == "cat" else _catalog_card(o, caps_by_id[o["id"]], pre) for k, o in lst)

    def sub_head(g, s, sub, lst, pre):
        """まとまりの見出し。まとまりのページがあるときは、そこへのリンクにする"""
        path = f'{g["id"]}/{s["id"]}/{sub["id"]}/'
        return f'<a href="{pre}{path}index.html">{e(sub["name"])} ›</a>' if sub_url(g, s, sub, lst) == path else e(sub["name"])

    def sub_toc(g, s):
        subs = sec_subs(g, s)
        return ('<p class="subtoc">' + "".join(f'<a href="#{s["id"]}-{sub["id"]}">{e(sub["name"])}</a>' for sub, _ in subs) + '</p>'
                if len(subs) > 1 else "")

    def sub_forms(s, sub, lst):
        """まとまりの中の「形」（config の subs[].forms）。どの物どうしを安い順に並べてよいかは、config に書いたものだけを使う（推測しない）：
          {"id", "name", "ids": [カタログ id], "cross": [比較ページ id], "lists": [[id, 見出し, [行]]], "omit", "note"}
        lists の 1 行は "カタログ/商品 id か group の id"（"|" でつなぐと、その中でいちばん安い 1 つを 1 行にする）。
        omit は、比較ページから安い順を出すときに外す物（"カタログ/商品 id か group の id"。粉末・ドラム式専用など、用途や形が違う物）。
        forms が無いまとまりは、カタログの半分以上がこのまとまりにある比較ページ（cross_pages）を、そのまま「形」として使う。
        どの形にも入っていないカタログは、最後の「そのほか」に出す"""
        here = {o["id"]: (k, o) for k, o in lst}
        xs = {x["id"]: x for x in cross}
        forms = sub.get("forms")
        if forms is None:
            forms = [{"id": x["id"], "name": re.sub(r"の(?:ブランド|シリーズ|メーカー)比較.*$", "", x["label"]), "cross": [x["id"]], "ids": x["catalogs"]}
                     for x in cross if 2 * sum(c in here for c in x["catalogs"]) >= len(x["catalogs"])]
        out, used = [], set()
        for f in forms:
            got = [here[i] for i in f.get("ids", []) if i in here]
            used |= {i for i in f.get("ids", []) if i in here}
            fx = [xs[i] for i in f.get("cross", []) if i in xs]
            if got or fx:
                out.append({**f, "got": got, "xs": fx})
        rest = [here[i] for i in here if i not in used]
        if rest:
            out.append({"id": "other", "name": "そのほか" if out else sub["name"], "got": rest, "xs": []})
        return out

    def form_lists(f, pre, tops=None):
        """1 つの形の「安い順」。比較ページがあるものは、ブランドごとの最安だけを短く出して、全商品の表は比較ページへ送る（同じ表を 2 つ作らない）"""
        html_, omit = "", set(f.get("omit", []))
        for x in f["xs"]:
            have = [(cg, caps) for cg, caps in catalogs if cg["id"] in x["catalogs"]]
            for it in x["items"]:
                rows, k = _cross_rows(have, x["unit"], it)
                best = {}
                for cg, sm in rows:  # カタログ（ブランド）ごとに最安の 1 つ
                    if omit & {f'{cg["id"]}/{sm["fl"]["id"]}', f'{cg["id"]}/{sm["fl"].get("group")}'}:
                        continue
                    best.setdefault(cg["id"], (cg, sm, sm["box"]["per_cup"] / k[cg["id"]] * x["price_per"]))
                one = _form_list(it[1], x["_pl"], x["price_unit"], list(best.values())[:5], pre, x.get("row_label") != "item")
                if one and tops is not None:
                    tops.append((it[1], x["_pl"], x["price_unit"], list(best.values())[0]))
                html_ += one
            html_ += f'<p class="fmore"><a href="{pre}{x["id"]}/index.html">{e(x["label"])}：全商品を見る ›</a></p>'
        for _, head, members in f.get("lists", []):
            rows, u = [], None
            for m in members:
                cid, _, pick = m.partition("/")
                cg = next((o for k, o in f["got"] if k == "cg" and o["id"] == cid), None)
                # 型番・対応機種で決まる物は、書き間違えても安い順に出さない
                if not cg or design.answer_mode(cg) == "none":
                    continue
                want = set(pick.split("|")) if pick else None
                got = [sm for sm in caps_by_id[cid] if want is None or sm["fl"]["id"] in want or sm["fl"].get("group") in want]
                if got:
                    u = u or cg
                    sm = min(got, key=lambda sm: sm["box"]["per_cup"])
                    rows.append((cg, sm, sm["box"]["per_cup"] / _unit_scale(cg["unit"], u["unit"]) * u["price_per"]))
            if rows:
                rows.sort(key=lambda r: r[2])
                one = _form_list(head, u["per_label"], u["price_unit"], rows, pre)
                if one and tops is not None:
                    tops.append((head, u["per_label"], u["price_unit"], rows[0]))
                html_ += one
        return html_

    def sub_url(g, s, sub, lst, many=True):
        """まとまりへのリンク先（ルートから）。薄いページ・重複を作らないための基準：
        - カタログが 1 つだけ → そのカタログの一覧ページ（同じ中身になるので、まとまりのページは作らない）
        - 安い順（比較ページか forms の lists）が出せるか、カタログが 4 つ以上 → まとまりのページ
        - それ以外（安い順の無い 2〜3 個の一覧）→ 中分類ページの見出し（#food-coffee など）"""
        if len(lst) == 1:
            return f'{lst[0][1].get("dir") or lst[0][1]["id"]}/'
        # page: true のまとまりは、数が減ってもページを残す（公開した URL を消さないため）
        if sub["id"] != "other" and (sub.get("page") or len(lst) >= 4 or any(form_lists(f, "") for f in sub_forms(s, sub, lst))):
            return f'{g["id"]}/{s["id"]}/{sub["id"]}/'
        return f'{g["id"]}/{s["id"]}/' + (f'#{s["id"]}-{sub["id"]}' if many else "")

    def also_links(sub, pre):
        """本体 ↔ 替えの部品のカタログへのリンク（config の subs[].also＝{"name": 見出し, "ids": [カタログ id]}）"""
        cgs = {cg["id"]: cg for cg, _ in catalogs if cg["id"] in caps_by_id}
        lis = "".join(f'<li><a href="{pre}{cgs[i]["dir"]}/index.html">{e(cgs[i]["hub_name"])}</a></li>' for i in (sub.get("also") or {}).get("ids", []) if i in cgs)
        return f'<h2>{e(sub["also"]["name"])}</h2><ul class="mxs">{lis}</ul>' if lis else ""

    def single_links(got, pre, shown):
        """商品が 1 つだけのシリーズは一覧を開いても 1 つしか無いので、商品ページへ直接のリンクも出す（shown＝上の「安い順」に出ている物は除く）"""
        xs = [(o, caps_by_id[o["id"]][0]) for k, o in got if k == "cg" and len(caps_by_id[o["id"]]) == 1]
        xs = [(o, sm) for o, sm in xs if f'{pre}{o["dir"]}/{sm["fl"]["id"]}/index.html' not in shown]
        if not xs:
            return ""
        return ('<h3>商品が1つだけのシリーズ（商品ページへ）</h3><ul class="mxs sibs peers">'
                + "".join(f'<li><a href="{pre}{o["dir"]}/{sm["fl"]["id"]}/index.html">{e(sm["fl"]["name"])}'
                          f'<span>1{e(sm["pk"])}で買う最安 {_pc(sm["box"]["per_unit"])}円/{e(o["price_unit"])}</span></a></li>' for o, sm in xs) + '</ul>')

    def sub_pages(g, s):
        """まとまりごとのページ（/<大分類>/<中分類>/<まとまり>/）。形のボタン → 安い順 → ブランドから選ぶ。作ったページのパスを返す"""
        out, pre, subs = [], "../../../", sec_subs(g, s)
        urls = {sub["id"]: sub_url(g, s, sub, lst) for sub, lst in subs}
        for sub, lst in subs:
            path = f'{g["id"]}/{s["id"]}/{sub["id"]}/'
            if urls[sub["id"]] != path:
                continue
            forms = sub_forms(s, sub, lst)
            name = re.sub(r"（.*?）", "", sub["name"])
            tname = _SUB_TITLE.get(f'{s["id"]}-{sub["id"]}', name)  # 検索結果に出る title・description での呼び方
            alc = any(o.get("alcohol") for _, o in lst)
            model = any(k == "cg" and design.answer_mode(o) == "none" for k, o in lst) and g["id"] == models.GROUP
            mrows = [x for cg, summ in catalogs if model and cg["id"] in sub["ids"] for x in capsules.compat_index(cg, summ)]
            panes, ranked, tops = "", False, []
            for f in forms:
                fl = form_lists(f, pre, tops)
                ranked = ranked or bool(fl)
                panes += (f'<section class="pane" id="f-{e(f["id"])}">' + (f'<h2>{e(f["name"])}</h2>' if len(forms) > 1 else "")
                          + (f'<p class="small fnote">{e(f["note"])}</p>' if f.get("note") else "")
                          + (f'<p class="muted small">ブランド・シリーズごとに、1個（1箱・1袋など）で買うときにいちばん安い1つを、安い順に{"5つまで" if f["xs"] else ""}並べています。</p>{fl}' if fl else "")
                          + (f'<h3>ブランドから選ぶ</h3><div class="clist">{sub_cards(f["got"], pre)}</div>' if f["got"] else "")
                          + single_links(f["got"], pre, fl) + '</section>')
            chips = ('<nav class="fchips" aria-label="形で分ける">' + "".join(f'<a href="#f-{e(f["id"])}">{e(f["name"])}</a>' for f in forms) + '</nav>'
                     if len(forms) > 1 else "")
            n = sum(len(caps_by_id[o["id"]]) for k, o in lst if k == "cg")
            kinds = all_kinds = "・".join(f["name"] for f in forms if f["id"] != "other")
            lead = (f"{len(lst)}シリーズ・{n}商品を、"
                    + ("ブランドをまたいで単位あたりの値段が安い順に比べられます。" if ranked else "シリーズごとに単位あたりの値段で比べられます。"))
            daily_ = "価格は毎日記録しています。"
            # 括弧の中の種類が全部、名前にも書いてあるときは括弧を付けない（「ハンドソープ・手指の消毒液…（ハンドソープ・手指の消毒液）」になるため）
            if all(f["name"] in tname for f in forms if f["id"] != "other"):
                kinds = ""
            fk = _fit_names(kinds.split("・"), DESC_MAX - len(f"{tname}（）の{lead}{daily_}")) if len(forms) > 1 and kinds else ""
            what = f'{tname}{f"（{fk}）" if fk else ""}の{lead}{daily_}'
            heads_ = {h["slug"]: h for k, o in lst for h in _guides_for(heads, o.get("dir") or o["id"])}
            others = "".join(f'<li><a href="{pre}{urls[sb["id"]].replace("#", "index.html#") if "#" in urls[sb["id"]] else urls[sb["id"]] + "index.html"}">{e(sb.get("short") or sb["name"])}</a></li>'
                             for sb, _ in subs if sb["id"] != sub["id"])
            body = (f'{design.tag(s["id"] if g["id"] == "daily" else g["id"], pre)}<h1>{e(name)}</h1>{capsules.ALCOHOL_TOP if alc else ""}<p>{e(lead)}</p>'
                    + _sub_tops(tops, pre)
                    + _guide_bar(list(heads_.values())[:2], pre)
                    + (models.finder_html(pre, updated, mrows[0]["body"], "本体の型番で探す", what=models.kinds_text(mrows)) if mrows else "")
                    + f'<div class="forms">{chips}{panes}</div>{design.FORM_JS if chips else ""}'
                    + also_links(sub, pre)
                    + (f'<h2>{e(s["name"])}のほかの種類</h2><ul class="mxs">{others}</ul>' if others else "")
                    + f'<p class="kall"><a href="../index.html">{e(s["name"])}をすべて見る ›</a></p>{capsules.ALCOHOL_BOTTOM if alc else ""}'
                    + f'<p class="muted small">※ 価格はYahoo!ショッピングの公開情報から自動で取得しています（商品ごとに順に取得。このページの更新：{e(updated)}）。単位あたりの値段に、送料・ポイントは含みません。</p>')
            title = f"{tname}の最安値{'をブランドで比較' if ranked else 'の一覧'}" + (f"（{kinds}）" if len(forms) > 1 and kinds and len(kinds) <= 24 else "")
            if (len(title) < 25 or tname != name) and not title.endswith("）"):  # 短い題名は、何をどの単位で比べるページかが分かる形にする（商品数は日によって変わるので題名には入れない）
                cgs = [o for k, o in lst if k == "cg"]
                units = [u + "の" if u else "" for u in (_main_units(cgs, 2), _main_units(cgs, 1), "")]
                # 「トイレ（洗剤・洗浄剤・そうじシート）」のように括弧で中身がわかる名前は、40 字に収まれば括弧ごと使う
                title = next((t for nm in dict.fromkeys((sub["name"] if tname == name else tname, tname)) for u in units
                              if len(t := f"{nm} 最安値｜{len(lst)}シリーズの{u}価格を毎日比較") <= 40), title)
            write(f"{path}index.html", page(conf, title, body, 3, what, updated,
                                            [*group_trail(conf, {"group": g["id"], "section": s["id"]}), (name, path)]))
            sub_pages_made.append((name, path, s["name"], f'{sub["name"]} {sub.get("short", "")} {all_kinds}'))
            out.append(path)
        return out

    sub_pages_made = []

    def sub_blocks(g, s, pre, tag):
        subs = sec_subs(g, s)
        # お酒：価格の出るカードより上に20歳未満への注意、下に飲酒運転などの注意（BACKLOG 0sake）
        top, bottom = (capsules.ALCOHOL_TOP, capsules.ALCOHOL_BOTTOM) if any(o.get("alcohol") for _, lst in subs for _, o in lst) else ("", "")
        if len(subs) <= 1:
            return f'{top}<div class="clist">{sub_cards(subs[0][1], pre) if subs else ""}</div>{bottom}'
        return top + "".join(f'<{tag} id="{s["id"]}-{sub["id"]}" class="subh">{sub_head(g, s, sub, lst, pre)} <span class="muted small">{len(lst)}種類</span></{tag}>'
                       f'<div class="clist">{sub_cards(lst, pre)}</div>' for sub, lst in subs) + bottom

    def group_body_cards(g):
        """大分類ページのカード。sections があれば小見出し（食品・飲料 / ペット など）ごとに分け、先頭に目次を付ける"""
        if not g.get("sections"):
            return f'<div class="clist">{group_cards(g, "../") or "<p class=muted>準備中です。</p>"}</div>'
        parts = [(s, group_cards(g, "../", s["id"])) for s in g["sections"]]
        parts = [(s, html) for s, html in parts if html]
        if not parts:
            return '<p class="muted">準備中です。</p>'
        toc = fold_toc([(s["id"], s["name"], [(f'{s["id"]}-{sub["id"]}', sub["name"]) for sub, _ in sec_subs(g, s)]) for s, _ in parts])
        return (toc
                + "".join(f'<h2 id="{s["id"]}">{design.badge(s["id"])}<a href="{s["id"]}/index.html">{e(s["name"])}</a></h2>{sub_blocks(g, s, "../", "h3")}'
                          f'<p class="kall"><a href="{s["id"]}/index.html">{e(s["name"])}をすべて見る ›</a></p>' for s, html in parts))

    def section_pages(g):
        """中分類ページ（/<大分類>/<中分類>/）。カードのある中分類だけ作り、作ったページのパスを返す"""
        parts = [(s, group_cards(g, "../../", s["id"])) for s in g.get("sections", [])]
        parts = [(s, html) for s, html in parts if html]
        out = []
        for s, html in parts:
            items = [c for c in g["cats"] if c.get("section") == s["id"]] + \
                    [cg for cg in g["catalogs"] if cg.get("section") == s["id"] and cg["id"] in caps_by_id]
            subs = sec_subs(g, s)
            # まとまりと単位を全部並べると長すぎるので、先頭から 120 字に収まるだけ書いて件数を添える（全部の名前は、すぐ下の目次・一覧に出る）
            if len(subs) > 1:
                names = [re.sub(r"（.*?）", "", sb["name"]) for sb, _ in subs if sb["id"] != "other"]
                count = f"{len(names)}分類・{len(items)}シリーズ"
            else:
                names, count = [c.get("hub_name") or c["name"] for c in items], f"{len(items)}シリーズ"
            n = sum(len(caps_by_id[c["id"]]) for c in items if c["id"] in caps_by_id)
            count += f"・{n}商品" if n else ""
            units = _main_units(items, 3)
            tname = _SUB_TITLE.get(s["id"])
            what = tname or (s["name"] if "・" in g["name"] else f'{g["name"]}の{s["name"]}')  # 「日用品・食品・ペットのうち日用品」とは書かない
            rest = f'の価格を毎日記録し、{units + "の" if units else ""}値段で比較します。'
            got = _fit_names(names, DESC_MAX - len(f"{what}（、{count}）{rest}"), "、", any(sb["id"] == "other" for sb, _ in subs[1:]))
            desc = f'{what}（{got}{"" if got.endswith("など") or not got else "の"}{count}）{rest}'
            others = [(o, _) for o, _ in parts if o["id"] != s["id"]]
            xs = [x for x in cross if x["group"] == g["id"] and x.get("section") == s["id"]]
            body = (f'<h1>{design.badge(s["id"])}{e(s["name"])}の価格比較</h1><p>{e(desc)}</p>'
                    + sub_toc(g, s) + sub_blocks(g, s, "../../", "h2")
                    + (f'<h2>ブランドをまたいで比べる</h2><ul class="guidelist">'
                       + "".join(f'<li><a href="../../{x["id"]}/index.html"><b>{e(x["label"])}</b></a></li>' for x in xs)
                       + '</ul>' if xs else "")
                    + (f'<h2>{e(g["name"])}のほかの分類</h2><ul class="guidelist">'
                       + "".join(f'<li><a href="../{o["id"]}/index.html">{e(o["name"])}</a></li>' for o, _ in others)
                       + '</ul>' if others else "")
                    + f'<p class="kall"><a href="../index.html">{e(g["name"])}をすべて見る ›</a></p>')
            write(f"{g['id']}/{s['id']}/index.html",
                  page(conf, f"{what}の価格比較・最安値（{_fit_names(names, 22)}）", body, 2, desc, updated,
                       [group_crumb(conf, g["id"]), (s["name"], f"{g['id']}/{s['id']}/")]))
            out.append(f"{g['id']}/{s['id']}/")
            out += sub_pages(g, s)
        return out

    # 大分類ページ
    glist = groups(conf)
    ranking = _ranking(conf, glist, cats, enriched, catalogs, deal_rows, today, write, updated)
    sec_urls = []
    for g in glist:
        sec_urls += section_pages(g)
        gids = {c["id"] for c in g["cats"]}
        gdeals = [d for d in recent if d["category"] in gids][:8]
        guse = [u for u in uses if u["category"] in gids]
        more = ([("../ranking/index.html", "ランキング（今週の値下げ額・単位あたりが安い順）")] if ranking else []) \
            + ([(f"../{netsuper.PATH}index.html", netsuper.LABEL)] if bundle and g["id"] == netsuper.GROUP else []) \
            + [(f"../{x['id']}/index.html", x["label"]) for x in cross if x["group"] == g["id"]] \
            + ([("../taiou/index.html", "本体の型番から消耗品を探す（対応表）")]
                if taiou and any(cg.get("compat") and cg["id"] in caps_by_id for cg in g["catalogs"]) else []) \
            + ([("../deals/index.html", "値下がり履歴（全カテゴリ）")] if gids else []) \
            + ([("../weekly/index.html", "週次まとめ")] if gids and weekly else []) \
            + ([("../guide/index.html", "選び方ガイド")] if guides else [])
        # 家電：本体の型番から消耗品を探す入力欄（対応表のあるカタログが 1 つも無いうちは出さない）
        mrows = [x for cg, summ in catalogs if cg["group"] == models.GROUP == g["id"] for x in capsules.compat_index(cg, summ)]
        body = (f'<h1>{design.badge(g["id"])}{e(g["name"])}の価格比較</h1><p>{e(g["desc"])}</p>'
                + (models.finder_html("../", updated, mrows[0]["body"], "家電の型番で、使える消耗品を探す", what=models.kinds_text(mrows)) if mrows else "")
                + (f'<p><b><a href="../{netsuper.PATH}index.html">{e(netsuper.LABEL)} ›</a></b></p>' if bundle and g["id"] == netsuper.GROUP else "")
                + group_body_cards(g)
                + zones((f'<h2>最近の値下がり</h2>{_deal_list(gdeals, cats, 1, paged)}' if gdeals else ""),
                (f'<h2>用途別の最安値</h2><ul class="guidelist">'
                   + "".join(f'<li><a href="../use/{u["id"]}/index.html"><b>{e(u["title"])}</b></a>（{u["n"]}商品）</li>' for u in guse)
                   + '</ul>' if guse else ""),
                (f'<h2>関連ページ</h2><ul class="guidelist">'
                   + "".join(f'<li><a href="{h}">{e(lbl)}</a></li>' for h, lbl in more) + '</ul>' if more else "")))
        write(f"{g['id']}/index.html", page(conf, GROUP_TITLES.get(g["id"], f"{g['name']}の価格比較・最安値"), body, 1, g["desc"], updated, [(g["name"], f"{g['id']}/")]))

    # トップ
    def sub_best(lst):
        """まとまりの代表（0h）：単価の単位がいちばん多いもののうち、最安の単価の商品。
        返り値は (写真の URL, 単価の文字, 単価の見出し, 商品名)。単価が出せないときは None"""
        cands = []  # (単位の文字, 単価, 単価の文字, 見出し, 写真, 名前)
        for k, o in lst:
            if k == "cg" and o.get("compatible"):  # 互換品は、まとまりの最安の代表にしない（純正品だけで出す）
                continue
            if k == "cg":
                cb = min(caps_by_id[o["id"]], key=lambda s: s["box"]["per_cup"])
                cands.append((f'円/{o["price_unit"]}', cb["box"]["per_unit"], f'{o["per_label"]} {_pc(cb["box"]["per_unit"])}円〜',
                              "最安単価", cb.get("img") or "", cb["fl"]["name"]))
            else:
                ups = sorted([x for x in enriched if x["cat"]["id"] == o["id"] and x["up"]], key=lambda x: x["up"])
                if ups:
                    pic_it = next((x["it"] for x in ups if x["it"]["image_url"]), None)
                    cands.append((o["unit_label"], ups[0]["up"], f'{unit_fmt(ups[0]["up"])}{o["unit_label"]}', "最安単価",
                                  pic_it["image_url"] if pic_it else "", shorten_name(ups[0]["it"]["name"], 40)))
        if not cands:
            return None
        units = [c[0] for c in cands]
        main = max(dict.fromkeys(units), key=units.count)  # 同数なら先に出てきた単位
        best = min((c for c in cands if c[0] == main), key=lambda c: c[1])
        img = best[4] or next((c[4] for c in sorted(cands, key=lambda c: (c[0] != main, c[1])) if c[4]), "")
        return img, best[2], best[3], best[5]

    def sub_pic(lst):
        """まとまりの写真。単価の代表が無いとき（互換品だけなど）は、最初に見つかった写真"""
        b = sub_best(lst)
        return (b[0] if b else "") or next((s["img"] for k, o in lst if k == "cg" for s in caps_by_id[o["id"]] if s.get("img")), "")

    def genre_menu():
        """「種類からさがす」の中身。ジャンル（design.MENU_ORDER）ごとの種類（名前, ルートからの URL, 写真）。中身の無いジャンルは出さない。
        名前は config の subs（中分類の無いガジェットはカテゴリ）の short、無ければ name"""
        out = []
        for k in design.MENU_ORDER:
            xs, hs = [], []
            for g in glist:
                if g["id"] == k and not g.get("sections"):
                    xs += [(o.get("short") or o.get("hub_name") or o["name"], f'{o.get("dir") or o["id"]}/', sub_pic([(t, o)]))
                           for t, o in [("cat", c) for c in g["cats"]] + [("cg", cg) for cg in g["catalogs"] if cg["id"] in caps_by_id]]
                for s in g.get("sections", []):
                    if k != (s["id"] if g["id"] == "daily" else g["id"]):
                        continue
                    subs = sec_subs(g, s)
                    if subs and g["id"] != "daily" and len(g["sections"]) > 1:  # 家電：「小物家電」「消耗品・交換部品」の見出し
                        hs.append((s["name"], len(xs)))
                    xs += [(sub.get("short") or sub["name"], sub_url(g, s, sub, lst, len(subs) > 1), sub_pic(lst))
                           for sub, lst in subs]
            if xs:
                out.append({"id": k, "name": design.GENRES[k]["name"], "url": design.GENRES[k]["url"], "items": xs, **({"heads": hs} if len(hs) > 1 else {})})
        return out

    menu = genre_menu()
    mlinks = ([("値下がり履歴", "deals/")] + ([("ランキング", "ranking/")] if ranking else []) + ([("選び方ガイド", "guide/")] if guides else [])
              + ([("本体の型番から消耗品を探す", "taiou/")] if taiou else []) + ([("用途別の最安値", "use/")] if uses else [])
              + ([("週次まとめ", "weekly/")] if weekly else []) + ([("リコール情報", "recall/")] if _SITE.get("recall_on") else [])
              + [(g["name"], f'{g["id"]}/') for g in glist])
    menu_json = json.dumps(
        {"genres": [{**m, "icon": design.icon(m["id"]), **({"note": design.SAKE_NOTE} if m["id"] == "sake" else {})} for m in menu], "links": mlinks},
        ensure_ascii=False, separators=(",", ":"))
    set_late(MENU_V, menu_json)
    _write("assets/menu.json", menu_json)
    write("menu/index.html", page(conf, f'種類から最安値をさがす｜{"・".join(m["name"] for m in menu)}の一覧', "<h1>種類からさがす</h1><p>さがしている物の種類を選ぶと、単位あたりの値段の比較へ移ります。</p>"
                                  + "".join(f'<h2 id="{m["id"]}">{design.badge(m["id"])}{e(m["name"])}</h2>{design.tiles(m, "../")}' for m in menu)
                                  + '<h2>ほかの入口</h2><ul class="mxs">' + "".join(f'<li><a href="../{u}">{e(n)}</a></li>' for n, u in mlinks) + '</ul>', 1,
                                  f'{"・".join(m["name"] for m in menu)}の種類の一覧です。種類を選ぶと、単位あたりの値段の比較へ移ります。', updated, [("種類からさがす", "menu/")]))

    def top_finder(g):
        """トップの家電の見出しの下に、型番の入力欄（/kaden/ と同じ部品）"""
        mrows = [x for cg, summ in catalogs if cg["group"] == models.GROUP == g["id"] for x in capsules.compat_index(cg, summ)]
        return models.finder_html("", updated, mrows[0]["body"], "家電の型番で、使える消耗品を探す", what=models.kinds_text(mrows), level=3) if mrows else ""

    calcs = [cg for cg, _ in catalogs if cg.get("calc")]

    def calc_kind(cg):
        """計算ツールのまとまり（トップの入口と /calc/ の見出し）"""
        if cg.get("section") == "pet":
            return ("pet", "ペットのおやつ")
        if cg.get("section") == "home":
            return ("home", "日用品")
        n = cg.get("hub_name", "")
        if any(w in n for w in ("コーヒー", "珈琲", "ブレンディ", "ドルチェ", "ドリップポッド", "カフェ", "ブラック")):
            return ("coffee", "コーヒー")
        return ("drink", "飲み物")
    korder = ["coffee", "drink", "pet", "home"]
    kinds = sorted({calc_kind(cg) for cg in calcs}, key=lambda k: korder.index(k[0]))
    by_kind = [(k, [cg for cg in calcs if calc_kind(cg) == k]) for k in kinds]
    if calcs:
        cbody = ('<h1>1か月の費用を計算する</h1><p>1日に使う量を入れると、今日いちばん安い1杯・1本・100mLあたりなどの値段（まとめ買いを含む・送料は含まない）で、'
                 '1か月（30日）の費用の目安を出します。計算は各ページの「1か月の費用を計算する」の欄で行います。</p>'
                 + "".join(f'<h2 id="{kid}">{e(kname)}</h2><div class="cards">'
                           + "".join(f'<a class="card" href="../{cg["dir"]}/#calc"><h3>{e(cg["hub_name"])}</h3>'
                                     f'<p class="muted small">入れるもの：{e(cg["calc"]["label"])}</p></a>' for cg in lst)
                           + '</div>' for (kid, kname), lst in by_kind))
        cnames = "・".join(kname for (_, kname), _ in by_kind)
        write("calc/index.html", page(conf, f"1か月の費用を計算する（{cnames}）", cbody, 1,
                                      f"{cnames}の1か月（30日）の費用の目安を計算できるページの一覧。1日に使う量を入れると、今日いちばん安い単価（まとめ買いを含む・送料は含まない）で計算します。",
                                      updated, [("1か月の費用の計算", "calc/")]))

    def ecard(title, desc, links):
        lis = "".join(f'<li><a href="{h}">{e(t)}</a></li>' for h, t in links)
        return f'<div class="card"><h3>{e(title)}</h3><p class="edesc">{e(desc)}</p><ul class="elinks">{lis}</ul></div>'
    entry = ('<nav class="entry" aria-label="目的から選ぶ">'
             + ecard("いま安いもの", "値下げ額や単価が安い順に見る",
                     ([("ranking/index.html", "ランキング")] if ranking else []) + [("deals/index.html", "値下がり履歴")])
             + ecard("得な量で買う", "箱買いを1本・100mLあたりで比べる",
                     [("daily/index.html", "日用品・食品・ペット")] + ([(f"{netsuper.PATH}index.html", "まとめて届く店で買えるもの")] if bundle else []) + ([("taiou/index.html", "型番から消耗品を探す")] if taiou else []))
             + (ecard("選び方を知る", "容量や種類の選び方を解説",
                      [(f"guide/#{t}", f"{n}（{len(lst)}）") for t, n, lst in guide_tags] + [("guide/index.html", "すべてのガイド")]) if guides else "")
             + (ecard("計算する", "1日に使う量から1か月の費用を出す",
                      [(f"calc/#{kid}", f"{kname}（{len(lst)}）") for (kid, kname), lst in by_kind]
                      + [("calc/index.html", "すべての計算ツール")]) if calcs else "")
             + '</nav>'
             # リコール情報への控えめな入口（ユーザーの指示 2026-12-19：わかる所に置くが、目立たせない）
             + ('<p class="kall"><a href="recall/">リコール情報（消費者庁の発表・毎日更新） ›</a></p>' if _SITE.get("recall_on") else ""))
    use_groups = []
    for u in uses:
        if u["category"] in cats:
            if not use_groups or use_groups[-1][0] != u["category"]:
                use_groups.append((u["category"], []))
            use_groups[-1][1].append(u)
    # きょうの最安：ジャンルごとに決まった数だけ、載せるカタログを日替わりで選ぶ（互換品は出さない）
    cands: dict = {}
    for cg, summ in catalogs:
        xs = sorted([s for s in summ if s["box"].get("image_url")], key=lambda s: s["box"]["per_cup"])
        if xs and not cg.get("compatible"):
            s, o = xs[0], xs[0]["box"]
            cands.setdefault(design.genre(cg), []).append(
                {"genre": design.genre(cg), "id": cg["id"], "img": o["image_url"], "sub": cg["hub_name"], "name": s["fl"]["name"],
                 "href": f'{cg["dir"]}/index.html', "per": _pc(o["per_unit"]), "unit": cg["price_unit"], "total": f'{yen(o["price"])}（' + _qty(o["cups"], cg["unit"]) + '分）'})
    for c in conf["categories"]:
        for x in _cheap(c, [x for x in enriched if x["cat"]["id"] == c["id"]], 1):
            cands.setdefault(design.genre(c), []).append(
                {"genre": design.genre(c), "id": c["id"], "img": x["it"]["image_url"], "sub": c["name"], "name": shorten_name(x["it"]["name"], 40),
                 "href": f'{c["id"]}/index.html', "per": unit_fmt(x["up"]), "unit": c["unit_label"].removeprefix("円/"), "total": yen(x["it"]["last_price"])})
    todays = {k: design.rotate(v, 2, today, lambda c: c["id"]) for k, v in cands.items()}
    picked = [todays[k][i] for k, i in (("food", 0), ("gadget", 0), ("home", 0), ("pet", 0), ("kaden", 0), ("food", 1), ("gadget", 1), ("home", 1))
              if len(todays.get(k, [])) > i]
    today_html = ('<div class="sech"><h2>きょうの最安</h2>' + ('<a href="ranking/index.html">ランキングを見る ›</a>' if ranking else "") + '</div>'
                  '<p class="muted small">それぞれの種類で、1本・1GBなどの単位あたりが一番安い出品です（Yahoo!ショッピング・送料は別の場合があります）。種類は日替わりです。</p>'
                  + design.cards(picked)) if picked else ""
    tagline = "".join(f"<span>{e(x)}</span>" for x in re.split(r"(?<=、)", conf["site"].get("tagline", conf["site"]["title"])))
    body = (f'<section class="hero2"><div class="in"><div><h1>{tagline}</h1><p>価格を毎日記録して、1本・1GBあたりで比べています。</p>'
            f'<p class="upd">最終更新: {e(updated)}</p></div>{design.ART}</div></section>{design.picker(menu, {g["id"]: top_finder(g) for g in glist})}'
            f'{today_html}<div class="sech"><h2>目的から選ぶ</h2></div>{entry}'
            + zones((f'<h2>最近の値下がり・最安値</h2>{_deal_list(recent[:8], cats, 0, paged)}'
            f'{"<p class=small><a href=deals/index.html><b>値下がり履歴をすべて見る ›</b></a></p>" if len(recent) > 8 else ""}' if recent else ""),
            # 0e (c)：用途別は個別ページを並べず、カテゴリごとのまとまり（件数と代表例）だけ。個別は /use/ と大分類ページからたどる
            (f'<h2>用途別の最安値</h2><div class="cards">'
               + "".join(f'<a class="card subtile" href="use/index.html#{e(cid)}"><h3>{e(cats[cid]["name"])}</h3>'
                         f'<p class="muted small">{len(us)}つの用途：{e("・".join(u["short"] for u in us[:2]))}{"など" if len(us) > 2 else ""}</p></a>'
                         for cid, us in use_groups)
               + '</div><p class="kall"><a href="use/index.html">用途別の最安値をすべて見る ›</a></p>' if uses else ""),
            (f'<h2>週次まとめ</h2><ul class="guidelist">'
               + "".join(f'<li><a href="weekly/{x["slug"]}/index.html"><b>{e(x["label"])} 値下がりまとめ</b></a></li>' for x in weekly[:3])
               + '</ul>' if weekly else ""),
            # 0h (b)：ガイドはカード（新しい順に 6 本まで）
            (f'<h2><a href="guide/index.html">選び方ガイド</a></h2><div class="gcards">'
               + "".join(_guide_card(g, "guide/") for g in guides[:6])
               + f'</div><p class="small"><a href="guide/index.html">選び方ガイドをすべて見る（{len(guides)}本）›</a></p>'
               if guides else "")))
    base_ = conf["site"].get("base_url", "").rstrip("/")
    write("index.html", page(conf, conf["site"]["title"], body, 0, updated=updated, band=HOW_BAND,
                             ld={"@context": "https://schema.org", "@type": "WebSite", "name": conf["site"].get("name", conf["site"]["title"]),
                                 "alternateName": "pricelog.jp", "url": f"{base_}/"} if base_ else None))
    # 見つからないページ（GitHub Pages が 404 のときに出す）。どの深さの URL でも出るので、リンクは <base> でルートから数える
    _write("404.html", page(conf, "ページが見つかりません", "<h1>ページが見つかりません</h1><p>URL が変わったか、取り扱いが終わった商品のページかもしれません。"
                            "上の検索欄に商品名・味・型番を入れるか、種類からお探しください。</p><ul class=\"mxs\">"
                            + "".join(f'<li><a href="{g["id"]}/index.html">{e(g["name"])}</a></li>' for g in glist)
                            + '<li><a href="menu/index.html">種類からさがす</a></li><li><a href="index.html">トップページ</a></li></ul>', 0, updated=updated, noindex=True)
           .replace("<head>", '<head><base href="/">', 1))

    # About
    s = conf["site"]
    amz_note = (f"<p>Amazonのアソシエイトとして、{e(s.get('name', s['title']))}は適格販売により収入を得ています。</p>"
                if s.get("amazon_tag") else "")
    n_jan = len({sku["jan"] for cg, _ in catalogs for fl in cg["items"] for sku in fl["skus"]})
    about = f"""<h1>このサイトについて</h1>
<p>当サイトは、Yahoo!ショッピング等の公開APIから、下の表の種類の商品の価格を定期的に自動取得し、価格推移・単位あたりの価格・値下がりを集計しています。JANコードで特定して比べている商品は、{len(catalogs)} シリーズ・{n_jan:,} 品番です（ガジェットは商品名から容量などを読み取っています）。</p>
<p>量の違う商品を同じ基準で比べられるように、1本・1枚・100mL・100g・1GB など、<b>単位あたりの価格</b>に直しています。どの単位で比べているかは、それぞれのページの見出しと表に書いています。</p>
<div class="tablewrap"><table class="spec">{"".join(f'<tr><th><a href="../{m["url"]}index.html">{e(m["name"])}</a></th><td>{"・".join(e(n) for n, _, _ in m["items"])}</td></tr>' for m in menu)}</table></div>
<h2>運営の目的</h2><p>{e(s.get("name", s["title"]))}は個人が運営しています。同じ商品でも、店・入り数・セットの組み方で値段が大きく変わる日用品・消耗品・ガジェットを、単位あたりの価格と値動きの記録で比べ、いつ・どの店で・どの量を買うと安いかを判断できるようにするためのサイトです。</p>
<h2>データの取り方と更新の頻度</h2><p>取得の間隔・送料の扱い・セット品の読み方・比較から外す出品は、<a href="data/index.html">価格の取り方とデータの決まり</a>にまとめています。サイトは GitHub Actions で 1 時間に 1 回ほど自動で作り直しており（混雑で抜けることがあります）、Yahoo!ショッピングの価格は、商品ごとに {conf.get("catalog_fetch", {}).get("min_interval_hours", 4)} 時間おきを目安に取り直しています。商品ごとに取得した時刻が違うため、各ページに取得時点を書いています。</p>
<h2>誤りを見つけたら</h2><p>価格・入り数・対応機種などの誤りに気づいたら、{'<a href="../contact/index.html">お問い合わせ</a>から' if s.get("contact_endpoint") else ""}どのページかを添えてお知らせください。確認して、誤りであれば直します。情報の出どころと掲載の決まりは<a href="../policy/index.html">運営方針</a>に書いています。</p>
<h2>広告について</h2><p>当サイトは、バリューコマース{"・Amazonアソシエイト・プログラム" if s.get("amazon_tag") else ""}{"・もしもアフィリエイト" if s.get("moshimo_rakuten_id") else ""}等のアフィリエイトプログラムを利用しています。リンク経由で商品が購入されると、当サイトに紹介料が支払われることがあります。掲載順位や判定は広告料によって変わりません。</p>{amz_note}
<p>Amazonの商品は、価格の記録・比較の対象にしていません。Amazonへのリンクは、商品を探すための検索リンクです。{"楽天市場へのリンクも検索リンクで、楽天市場の価格は、いまは記録・比較していません。" if s.get("moshimo_rakuten_id") else ""}</p>
<h2>判定の仕組み</h2><ul>
<li><b>30日最安値</b>: 過去30日間の日ごとの最安値をすべて下回った場合。記録が30日分たまるまでは「記録した○日の最安値」と、実際の日数で書きます。値段が一度も動いていない出品は「値動きなし」とします</li>
<li><b>普段より安い / 高い</b>: 過去30日の日ごとの最安値の中央値（普段の価格）との比較。3%を超えて下回ると「普段より安い」、5%を超えて上回ると「普段より高い」、その間は「普段どおりの価格」</li></ul>
<h2>ご注意</h2><p>スペックは商品名から自動抽出しているため、誤りを含む場合があります。価格・在庫・送料・ポイントは変動しますので、購入前に販売ページでご確認ください。商品の実使用レビューではありません。</p>"""
    write("about/index.html", page(conf, "このサイトについて：単位あたりの価格の比べ方と30日最安値の判定", about, 1, "プライスログの運営の目的、価格の集め方と更新の頻度、単位あたりの価格への直し方、「30日最安値」などの判定の仕組み、誤りを見つけたときの連絡先、扱っている商品の種類、広告についての説明です。", updated=updated, crumbs=[("このサイトについて", "about/")]))

    # 運営者情報・プライバシーポリシー
    op = e(s.get("operator_name", "運営者"))
    contact = s.get("contact_html", "")
    if s.get("contact_endpoint"):  # お問い合わせフォームを先に出す
        contact = '<a href="../contact/index.html">お問い合わせフォーム</a>' + (f"、または{contact}" if contact else "")
    operator = f"""<h1>運営者情報</h1>
<table class="spec"><tr><th>サイト名</th><td>{e(s['title'])}</td></tr>
<tr><th>運営者</th><td>{op}（個人）</td></tr>
<tr><th>お問い合わせ</th><td>{contact}</td></tr>
<tr><th>サイトの目的</th><td>ガジェット・日用品の価格推移と値下がり情報、容量あたり・1杯あたりの価格比較の提供</td></tr></table>
<h2>広告・アフィリエイトについて</h2>
<p>当サイトは、バリューコマース{"・もしもアフィリエイト" if s.get("moshimo_rakuten_id") else ""}等のアフィリエイトプログラムを利用しており、Yahoo!ショッピング・楽天市場の商品を紹介しています。リンク経由で商品が購入されると、当サイトに紹介料が支払われることがあります。掲載順位や判定は広告料によって変わりません。</p>{amz_note}
<h2>運営方針・免責事項</h2>
<p>情報の出どころ・更新のしかた・掲載の決まりは<a href="../policy/index.html">運営方針</a>に、掲載情報の扱いと責任の範囲は<a href="../disclaimer/index.html">免責事項</a>にまとめています。</p>"""
    write("operator/index.html", page(conf, "運営者情報：運営者・お問い合わせ先・サイトの目的・広告の利用", operator, 1, "プライスログの運営者、お問い合わせ先、サイトの目的、広告・アフィリエイトの利用を載せています。運営方針・免責事項へのリンクもあります。", updated=updated, crumbs=[("運営者情報", "operator/")]))
    _policy_pages(conf, write, updated, catalogs, n_jan)
    # 価格の取り方とデータの決まり（BACKLOG 0next (6)）。数値・語はコードと config から引く（capsules.py の除外の規則・catalog_fetch・quality）。
    # 「このサイトについて」（判定の仕組み・広告）と「運営者情報」（連絡先・免責）に書いてあることは、ここでは繰り返さずリンクする
    fc, qc = conf.get("catalog_fetch", {}), conf.get("quality", {})
    data = f"""<h1>価格の取り方とデータの決まり</h1>
<p>{e(s.get("name", s["title"]))}の価格が、どこから・いつ・どう取ったもので、どの出品を比較から外しているかの説明です。判定（30日最安値など）と広告の説明は<a href="../index.html">このサイトについて</a>にあります。</p>
<h2>どこの価格か</h2><ul>
<li>価格は<b>Yahoo!ショッピング</b>の公開 API から自動で取得しています。いま記録している出品は、すべて Yahoo!ショッピングのものです。検索の条件で「在庫あり」「新品」の出品だけを取っているので、在庫切れの出品は載りません。</li>
<li><b>Amazon</b>の価格は、規約に沿って取得・記録・比較していません。Amazonへのボタンは、商品名で検索するリンクです。</li>
<li><b>楽天市場</b>は、価格を取得する API がいまは使えないため、検索リンクだけにしています（価格は比べていません）。</li></ul>
<h2>いつ取っているか</h2><ul>
<li>取得は自動で、1 時間に 1 回ほど動きます（混雑で抜けることがあります）。</li>
<li>JAN コードで決めた商品（{len(catalogs)} シリーズ・{n_jan:,} 品番）は、JAN コードで検索し（安い順に最大 50 件）、1 回に最大 {fc.get("max_per_run", 0)} 件ずつ、取得が古い順に問い合わせます。前回の取得から {fc.get("min_interval_hours", 0)} 時間以内のものは取り直しません。そのため、品番ごとに取得した時刻が違います。</li>
<li>ガジェット（容量で比べる種類）は、種類ごとにレビュー件数の多い順の検索結果 {conf.get("yahoo", {}).get("hits", 30)} 件を、取得のたびに取り直しています。</li></ul>
<h2>日時の見方</h2><ul>
<li><b>取得時点</b>：表の価格を取得した日時です。「12/22 20:44 時点」は 1 回の取得、「12/22 9:05〜12/22 20:44 に取得」は、取得の時刻が違う出品が並んでいることを表します。</li>
<li><b>このページの更新</b>：ページを作り直した日時です。価格の取得より数時間あとのことがあります。</li>
<li>JAN コードで決めた商品のページには、品番ごとに最後に取得できた出品だけを出し、2 日より前の取得しかない出品は出しません。</li></ul>
<h2>送料の扱い</h2><ul>
<li>単位あたりの価格と順位は、<b>商品の価格だけ</b>で計算しています。送料・ポイント・クーポンは含みません。</li>
<li>各出品には、Yahoo!ショッピングの表示に合わせて「送料無料」「条件付き送料無料」「送料別」を付けています。送料別の店は、送料を足すと順位が変わることがあります。</li>
<li>一番安い出品が送料無料でないときは、商品ページに「送料無料の中で一番安い」出品も並べています。</li></ul>
<h2>セット品・まとめ売りの読み方</h2><ul>
<li>JAN コードで決めた商品は、1 パックの入り数（本数・枚数・容量など）を、メーカーの製品情報で確かめた値で持っています。公式の一覧に無いものは、多くの店で一致する商品名の表記で確かめています。</li>
<li>出品ごとに、商品名の「6個セット」「×2ケース」「48本」などから何パック・何本かを読み取り、価格を合計の数で割って「1本あたり」「1個あたり」などに直します。</li>
<li>商品名の数字が、その JAN の入り数と合わない出品は使いません。まとめ売りは、1 パックの入り数（または合計）が商品名に書かれているものだけ使います。</li>
<li>単位あたりの価格がありえない範囲の出品と、同じ商品のほかの出品の中央値から大きく外れる出品（セット数の読み違いの疑い）は外します。</li>
<li>ガジェットは商品名から容量（GB・mAh など）を読み取っています。単位あたりの価格が種類の中央値の {round(qc.get("min_unit_price_ratio", 0.5) * 100)}% 未満の出品、{qc.get("max_mah", 30000):,}mAh を超えるモバイルバッテリーは、表示の誤りの疑いがあるため外します。</li></ul>
<h2>比較から外す出品</h2>
<p>JAN コードで決めた商品では、商品名に次の表記がある出品を外しています（すべてのシリーズ共通）。</p>
<div class="tablewrap"><table class="spec">
<tr><th>個人が買えない</th><td>「法人限定」「法人様専用」など（「法人様向け」「法人宛のみ送料無料」は残します）</td></tr>
<tr><th>届く地域・受け取りが限られる</th><td>「○○県内配送限定」「店頭受取のみ」など</td></tr>
<tr><th>新品と条件が違う</th><td>「アウトレット」「訳あり」「中古」「展示品」「開封品」、外箱を開けて送る「【開封】」など</td></tr>
<tr><th>すぐには買えない</th><td>「[予約]」「予約受付中」「【欠品】」「メーカー欠品中」「(販売終了)」「【売り切れ】」「(品切れ)」など</td></tr>
<tr><th>期限が近い</th><td>賞味期限などの日付が {capsules.EXPIRY_SOON_DAYS} 日以内か、過ぎていると読める出品</td></tr>
<tr><th>別の商品</th><td>JAN コードが違う出品、ほかの味の名前がある出品、シリーズごとに決めた除外語（詰め合わせなど）がある出品</td></tr></table></div>
<p><b>取り寄せ</b>（「お取り寄せ」「[取寄]」「納期目安1-2週間」など）は買える出品なので外さず、店名の横に「取り寄せ」の印を付けています。届くまで日数がかかることがあります。</p>
<h2>誤りを見つけたら</h2>
<p>入り数・価格・対応機種などの誤りは、{'<a href="../../contact/index.html">お問い合わせフォーム</a>から' if s.get("contact_endpoint") else s.get("contact_html", "")}どの商品ページかを書いていただけると確かめやすくなります。掲載情報は自動で取得したもので、購入前に販売ページで最新の価格・送料・在庫をご確認ください（<a href="../../disclaimer/index.html">免責事項</a>）。</p>"""
    write("about/data/index.html", page(conf, "価格の取り方とデータの決まり｜送料・セット品・比較から外す出品", data, 2,
                                        "価格はYahoo!ショッピングから自動で取得。取得の間隔、送料の扱い、セット品の1個あたりへの直し方、比較から外す出品（法人限定・訳あり・予約など）、日時の見方の説明です。",
                                        updated=updated, crumbs=[("このサイトについて", "about/"), ("価格の取り方とデータの決まり", "about/data/")]))
    # Google が AdSense の利用サイトに求めている記載（https://support.google.com/adsense/answer/1348695）
    ads_note = "" if not s.get("adsense_client") else """
<p>当サイトは、Google LLC の広告サービス「Google AdSense」により、第三者が配信する広告を掲載することがあります。</p><ul>
<li>Google などの第三者配信事業者は、Cookie を使用して、利用者が当サイトやほかのウェブサイトに過去にアクセスした際の情報に基づく広告を配信します。</li>
<li>Google が広告 Cookie を使用することにより、Google とそのパートナーは、当サイトやほかのサイトへのアクセス情報に基づいて、利用者に適した広告を表示できます。</li>
<li>利用者は、Google の<a href="https://adssettings.google.com/" target="_blank" rel="noopener">広告設定</a>で、パーソナライズド広告を無効にできます。Google 以外の第三者配信事業者の Cookie によるパーソナライズド広告は、<a href="https://www.aboutads.info/" target="_blank" rel="noopener">www.aboutads.info</a>（英語）で無効にできます。</li>
<li>Google による情報の取扱いは、<a href="https://policies.google.com/technologies/ads?hl=ja" target="_blank" rel="noopener">Google の広告に関する説明</a>をご覧ください。</li></ul>"""
    form_note = ("<p>当サイトには、会員登録・コメントなど、個人情報を入力いただく機能はありません。"
                 "<a href=\"../contact/index.html\">お問い合わせフォーム</a>でいただいたお名前・メールアドレス・お問い合わせ内容は、お問い合わせへの返信と、掲載内容の確認・訂正にだけ使い、ほかの目的には使いません。"
                 "送信された内容は、Cloudflare, Inc. のサービスを通じて受け取り、GitHub, Inc. のサービス上の非公開の場所に保存します。法令にもとづく場合を除き、第三者に提供しません。</p>") if s.get("contact_endpoint") else \
        "<p>当サイトには、会員登録・コメント・問い合わせフォームなど、個人情報を入力いただく機能はありません。</p>"
    privacy = f"""<h1>プライバシーポリシー</h1>
<h2>個人情報の取得</h2>{form_note}
<h2>アクセス解析・Cookie</h2><p>当サイトは、Google Search Console によるサイト管理を行っています。文字の表示に Google Fonts（Google LLC が提供）を使用しており、ページを開くと、フォントを読み込むためにブラウザから Google のサーバーへ IP アドレス等が送信されます。また、アフィリエイトプログラム（バリューコマース{"、Amazonアソシエイト・プログラム" if s.get("amazon_tag") else ""}{"、もしもアフィリエイト" if s.get("moshimo_rakuten_id") else ""}等）の広告配信・成果計測のため、広告配信事業者が Cookie 等を使用することがあります。Cookie は、ブラウザの設定で無効にできます。Cookie には個人を特定する情報は含まれません。</p>
<h2>広告の配信について</h2><p>当サイトは、第三者配信の広告サービスを利用することがあります。広告配信事業者は、利用者の興味に応じた広告を表示するため、Cookie を使用する場合があります。</p>{ads_note}
<h2>外部リンク</h2><p>当サイトから移動した先のサイトでの情報の取扱いについて、責任を負いかねます。</p>
<h2>改定</h2><p>本ポリシーは、予告なく改定することがあります。</p>"""
    write("privacy/index.html", page(conf, "プライバシーポリシー：個人情報・アクセス解析・Cookieの扱い", privacy, 1, "プライスログでの個人情報の取得、アクセス解析、Google Fonts・アフィリエイト・広告配信での Cookie の利用と無効にする方法についての説明です。", updated=updated, crumbs=[("プライバシーポリシー", "privacy/")]))

    _contact(conf, write, updated)

    _search(conf, glist, enriched, catalogs, guides, uses, write, updated, cross, bundle, sub_pages_made, recall_made["search"] if recall_made else ())

    # robots / sitemap
    base = conf["site"].get("base_url", "").rstrip("/")
    _write("robots.txt", "User-agent: *\nAllow: /\n" + (f"Sitemap: {base}/sitemap.xml\n" if base else ""))
    if s.get("adsense_client"):  # 広告枠の販売者の宣言。番号は公開情報
        _write("ads.txt", f'google.com, {s["adsense_client"].removeprefix("ca-")}, DIRECT, f08c47fec0942fa0\n')
    if base:
        urls = [""] + [f"{g['id']}/" for g in glist] + sec_urls + ["menu/"] + (["taiou/"] if taiou else []) + model_urls + ([netsuper.PATH] if bundle else []) + maker_urls + [f"{x['id']}/" for x in cross] + (["ranking/"] if ranking else []) + (["calc/"] if calcs else []) + ["deals/", "about/", "about/data/", "policy/", "operator/", "privacy/", "disclaimer/"] + (["contact/"] if s.get("contact_endpoint") else []) + (["guide/"] + [f"guide/{g['slug']}/" for g in guides] if guides else []) + (["weekly/"] + [f"weekly/{x['slug']}/" for x in weekly]) + (["use/"] + [f"use/{u['id']}/" for u in uses]) + [f"{c['id']}/" for c in conf["categories"]] + [f"{c['id']}/{k['id']}/" for c in conf["categories"] for k in c.get("kinds", [])] + \
               [u for cg, caps in catalogs for u in [f"{cg['dir']}/"] + [f"{cg['dir']}/{s['fl']['id']}/" for s in caps if s['n'] > capsules.THIN_OFFERS] + ([f"{cg['dir']}/{cg['compat']['dir']}/"] if cg.get("compat") else [])] + \
               ([] if ITEM_NOINDEX else [f"item/{slug(x['it']['item_code'])}/" for x in enriched if not x.get("thin")]) + (recall_made["urls"] if recall_made else [])
        # lastmod は、正確なときだけ Google に使われる（公式の説明）。商品・カタログは最安値が最後に変わった日、毎日中身が変わる一覧は今日、
        # 変わった日がわからないページには書かない。SEO_BASE はページの作り（リンク・構造化データ）を大きく変えた日
        mod = {f"item/{slug(x['it']['item_code'])}/": x["changed"] for x in enriched}
        for cg, caps in catalogs:
            mod.update({f"{cg['dir']}/{s['fl']['id']}/": s["changed"] for s in caps})
            mod[f"{cg['dir']}/"] = max(s["changed"] for s in caps)
        mod.update(recall_made["mod"] if recall_made else {})
        mod = {u: max(d, SEO_BASE) for u, d in mod.items()}
        mod.update({u: today for u in ["", "ranking/", "deals/"] + [f"{g['id']}/" for g in glist] + sec_urls + [f"{c['id']}/" for c in conf["categories"]]})
        sm = "".join(f"<url><loc>{e(base)}/{u}</loc>{f'<lastmod>{mod[u]}</lastmod>' if u in mod else ''}</url>" for u in urls)
        _write("sitemap.xml", f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{sm}</urlset>')
    _patch_late()
    return count


SEO_BASE = "2026-12-17"


def changed_on(rows) -> str:
    """最安値が最後に変わった日。rows は [(日付, 値)]（日付の古い順）。1 日分しか無ければその日"""
    d = rows[0][0] if rows else ""
    for (_, a), (day, b) in zip(rows, rows[1:]):
        if a != b:
            d = day
    return d


def _asof(stamps) -> str:
    """カードの最安単価の下に出す、その価格を取った日時（例「12/19 05:42 時点」）。日時が無ければ何も出さない"""
    w = design.when([x for x in stamps if x])
    return f'<span class="muted small">{e(w)}</span>' if w else ""


def _offer_text(it, cat) -> str:
    """出品の容量・値段・送料のエスケープ済みの文（例「2TB 36,080円・送料込」）。容量か値段が無ければ空"""
    cap = capacity_label(it["capacity_gb"], it["mah"], cat["metric"])
    if not it["last_price"] or not cap or cap == "-":
        return ""
    return f'{e(cap)} {yen(it["last_price"])}・{"送料込" if it["postage_included"] else "送料別"}'


TORI_RE = re.compile(r"取り?寄せ?|取寄|納期(?:目安|約)?[0-9０-９][0-9０-９\-－−〜~～]*(?:週間|か月|ヶ月)(?:以上|~|〜)?|納期未定")
# 「[取寄]」「お取り寄せ」「取り寄せ商品」「取寄せ品」など。買える出品なので外さず、印を付ける。
# 「(納期目安1-2週間)」「《納期約３－４週間》」「納期未定」「納期2か月以上」も、すぐ届かない点が取り寄せと同じなので含める
# （DB の出品名で「納期」の付く 257 件はすべてこの形。「1週間消臭」「約2週間お試し」など納期でない「週間」は含めない）


def _tori(name: str) -> str:
    """出品名に取り寄せとあれば、店名・値段の横に付ける小さな印（すぐ届かない場合がある）。無ければ空"""
    return '<span class="badge" title="出品名に取り寄せ・納期（1-2週間など）の記載がある出品。届くまで日数がかかる場合があります">取り寄せ</span>' if TORI_RE.search(name or "") else ""


def cut70(name: str, limit: int) -> str:
    """そのまま limit 字で切り、切ったら末尾に「…」"""
    return name if len(name) <= limit else name[:limit - 1] + "…"


def keep_tori(name: str, limit: int, cut=cut70) -> str:
    """出品名を cut で limit 字に切る。取り寄せの語が切られて（または装飾として除かれて）見えなくなるなら、
    少し手前で切って末尾に「…取り寄せ」のように残す（印だけで名前に無いと、どこにそう書いてあるか分からないため）"""
    s = cut(name or "", limit)
    m = TORI_RE.search(name or "")
    if not m or TORI_RE.search(s):
        return s
    w = m.group()
    t = cut(name, limit - len(w) - 1)
    return (t if t.endswith("…") else t + " ") + w


def _offer_line(it, cat) -> str:
    """カードの最安単価の下に出す、その出品の容量・値段・送料。容量か値段が無ければ何も出さない"""
    t = _offer_text(it, cat)
    return f'<span class="small">{t}</span>' if t else ""


def _cat_card(cat, enriched, pre="") -> str:
    """カテゴリのカード（最安単価と追跡数）。pre は href の前に付ける相対パス"""
    xs = [x for x in enriched if x["cat"]["id"] == cat["id"]]
    ups = sorted([x for x in xs if x["up"]], key=lambda x: x["up"])
    best = ups[0] if ups else None
    best_html = (f'<div class="cprice"><span class="muted small">最安単価</span><b>{unit_fmt(best["up"])}{e(cat["unit_label"])}</b>'
                 f'{_offer_line(best["it"], cat)}<span class="small">{e(shorten_name(best["it"]["name"], 40))} {_tori(best["it"]["name"])}</span>{_asof([best["it"]["last_seen"]])}</div>') if best else ""
    pic_it = next((x["it"] for x in ups if x["it"]["image_url"]), None)  # 写真は、写真のある商品のうち単価がいちばん安いもの
    if cat.get("kinds"):  # 種類があるカテゴリは、種類をまたいだ1位を出さず、種類ごとの最安単価を出す
        lines, stamps = [], []
        for k in cat["kinds"]:
            ku = [x for x in ups if x.get("kind") == k["id"]]
            if ku:  # ups は単価の安い順なので、先頭がその種類の最安
                t = _offer_text(ku[0]["it"], cat)  # その種類の最安の出品の容量・値段・送料も並べる
                lines.append(f'{e(k["short"])} <b>{unit_fmt(ku[0]["up"])}{e(cat["unit_label"])}</b>' + (f'<span class="muted">（{t}）</span>' if t else ""))
                stamps.append(ku[0]["it"]["last_seen"])
        best_html = (f'<div class="cprice"><span class="muted small">最安単価</span>'
                     + "".join(f'<span class="small">{ln}</span>' for ln in lines) + _asof(stamps) + '</div>') if lines else ""
    return (f'<a class="card crow" href="{pre}{cat["id"]}/index.html">{_pic(pic_it["image_url"] if pic_it else "", 80)}'
            f'<div class="cmain"><h3>{e(cat["name"])}</h3><p class="muted small">{f"{len(xs)}商品を追跡中" if xs else "現在、取得できた出品はありません"}</p></div>{best_html}</a>')


def _catalog_card(cg, caps, pre="") -> str:
    """カタログ（1杯・1本あたり比較）のカード"""
    cb = min(caps, key=lambda s: s["box"]["per_cup"])
    cu, cpk = cg["unit"], cg["pack_word"]
    per100 = _per100(cg, cb["fl"], cb["box"])  # お酒など、容量（ml）を書いたカタログだけ
    # 1行のリスト：写真（いちばん安い商品）・名前と件数・最安単価（.clist の中ではリスト、.cards の中ではカードとして表示）
    return (f'<a class="card crow" href="{pre}{cg["dir"]}/index.html">{_pic(cb.get("img"), 80)}'
            f'<div class="cmain"><h3>{e(cg["card_title"])}</h3>'
            f'<p class="muted small">{len(caps)}種類・{sum(s["n"] for s in caps)}出品を{cg["per_label"]}あたりで比較</p></div>'
            f'<div class="cprice"><span class="muted small">1{cb.get("pk", cpk)}の最安</span><b>{_pc(cb["box"]["per_unit"])}円/{cg["price_unit"]}</b>'
            + (f'<span class="muted small">{per100}</span>' if per100 else "")
            + f'<span class="small">{e(cb["fl"]["name"])}</span>{_asof([cb["box"].get("last_seen")])}</div></a>')


# 選び方ガイドの分類（0h）。記事の先頭に <!-- tag: gadget|daily|kaden|howto --> があればそれを使い、無ければ slug をこの表で上から判定する。
# (slug の正規表現, 分類, 小さな絵文字, 写真を借りるカテゴリ id)。どれにも当たらない記事は GUIDE_DEFAULT
GUIDE_TAGS = {"gadget": "ガジェット", "daily": "日用品", "kaden": "家電", "howto": "買い方"}
GUIDE_RULES = [
    (r"genuine|kaden", "kaden", "🔌", None),
    (r"ssd", "gadget", "💾", "ssd"),
    (r"microsd|sd-?card", "gadget", "💳", "microsd"),
    (r"hdd", "gadget", "🗄️", "hdd"),
    (r"usb", "gadget", "🔑", "usb"),
    (r"portable-power", "gadget", "🔌", "portable-power"),
    (r"charger", "gadget", "🔌", "charger"),
    (r"battery|anker", "gadget", "🔋", "battery"),
    (r"coffee|drink|water|tea", "daily", "☕", None),
    (r"pet|cat|dog|churu", "daily", "🐾", None),
    (r"detergent|tissue|toilet|kitchen|home|daily", "daily", "🧴", None),
    (r"netsuper|super|shopping", "howto", "🛒", None),
    (r"unit-price|price|sale|point", "howto", "🧮", None),
]
GUIDE_DEFAULT = ("howto", "📘", None)


def _guide_kind(slug_, meta_tag=""):
    """記事の分類・絵文字・写真を借りるカテゴリ"""
    for pat, tag, emo, cat in GUIDE_RULES:
        if re.search(pat, slug_):
            return (meta_tag if meta_tag in GUIDE_TAGS else tag), emo, cat
    return (meta_tag if meta_tag in GUIDE_TAGS else GUIDE_DEFAULT[0]), GUIDE_DEFAULT[1], GUIDE_DEFAULT[2]


def _guide_heads() -> list[dict]:
    """articles/*.html の見出し情報だけを先に読む（一覧ページを書くときに、該当するガイドへのリンクを出すため）。
    どの一覧に出すかは、slug から決まるカテゴリ（GUIDE_RULES の 4 番目）と、記事の先頭の <!-- for: ssd, ranking --> （ページの最上位のフォルダ名）で決める。
    リンクの文字は <!-- short: ... -->（無ければタイトルの「｜」か「？」まで）"""
    out = []
    adir = SITE_DIR.parent / "articles"
    for f in sorted(adir.glob("*.html")) if adir.is_dir() else []:
        raw = f.read_text(encoding="utf-8")
        mt, mf = re.search(r"<!--\s*title:\s*(.*?)\s*-->", raw), re.search(r"<!--\s*for:\s*(.*?)\s*-->", raw)
        if not mt:
            continue
        tag, _, cat = _guide_kind(f.stem)
        short = re.search(r"(?<=<!-- short: ).*?(?= -->)", raw) or re.match(r"[^｜？]+？?", mt.group(1))
        out.append({"slug": f.stem, "short": short.group(0) if short else mt.group(1), "tag": tag, "cat": cat,
                    "main": bool(cat) and f.stem == f"{cat}-guide",
                    "for": [x.strip() for x in mf.group(1).split(",") if x.strip()] if mf else []})
    return out


def _guides_for(heads, top) -> list[dict]:
    """最上位のフォルダが top の一覧ページに出すガイド。その分類の選び方を先頭に、多くて 3 本。
    大分類（gadget など）のページには、その分類のカテゴリごとの選び方をすべて出す"""
    hub = [g for g in heads if g["main"] and g["tag"] == top]
    if hub:
        return hub
    got = [g for g in heads if g["cat"] == top or top in g["for"] or g["slug"] == f"{top}-guide"]  # 「<フォルダ名>-guide」はそのフォルダの選び方
    return sorted(got, key=lambda g: (not g["main"], g["cat"] != top, g["slug"]))[:3]


def _guide_bar(gs, r) -> str:
    """一覧ページの上のほうに出す、選び方ガイドへのリンク"""
    if not gs:
        return ""
    return ('<nav class="gbar" aria-label="選び方ガイド"><b>選び方ガイド</b>'
            + "".join(f'<a href="{r}guide/{g["slug"]}/index.html">{e(g["short"])} ›</a>' for g in gs) + '</nav>')


def _guide_side(heads, g, toc, cat) -> str:
    """ガイドの横の欄。PC では本文の右に目次・価格の一覧・ほかのガイドを出す（本文は読みやすい幅のままで、右側を空けない）。
    スマホでは本文の下に並び、目次は本文の中のものを使う"""
    others = sorted((x for x in heads if x["slug"] != g["slug"]), key=lambda x: (x["tag"] != g["tag"], not x["main"], x["slug"]))[:4]
    return ('<aside class="gside">' + (f'<div class="sidetoc">{toc}</div>' if toc else "")
            + (f'<div class="sbx"><b>価格を比べる</b><a href="../../{cat["id"]}/index.html">{e(cat["name"])}の最安値 ›</a></div>' if cat else "")
            + ('<div class="sbx"><b>ほかの選び方ガイド</b>' + "".join(f'<a href="../{x["slug"]}/index.html">{e(x["short"])} ›</a>' for x in others)
               + '</div>' if others else "") + '</aside>')


def _form_kin(conf) -> dict:
    """カタログ id → 同じ「形」（config の groups[].sections[].subs[].forms[].ids）に入っているほかのカタログ id。
    ガイドの無いカタログに、同じ種類の商品のガイドを受け継がせるのに使う（種類が違うカタログには広げない）"""
    kin = {}
    for g in conf.get("groups", []):
        for s in g.get("sections", []):
            for sub in s.get("subs", []):
                for f in sub.get("forms") or []:
                    ids = f.get("ids", [])
                    for i in ids:
                        kin.setdefault(i, []).extend(x for x in ids if x != i and x not in kin[i])
    return kin


def _sub_kin(conf) -> dict:
    """カタログ id → 同じ「種類」（config の groups[].sections[].subs[].ids。例：乾電池・掃除機の紙パック）に入っているほかのカタログ id。
    同じ形（_form_kin）にもガイドが無いとき、同じ種類のカタログに向けたガイドを受け継がせるのに使う（Search Console (5)）。
    値は (大分類の id, ほかのカタログ id)。種類の中に別の物が混じることがある（キッチン用品の浄水器など）ので、受け継ぐのは大分類が同じか「howto」のガイドだけ"""
    kin = {}
    for g in conf.get("groups", []):
        for s in g.get("sections", []):
            for sub in s.get("subs", []):
                ids = list(sub.get("ids") or []) + [i for f in sub.get("forms") or [] for i in f.get("ids", [])]
                for i in ids:
                    kin.setdefault(i, (g.get("id"), []))[1].extend(x for x in ids if x != i and x not in kin[i][1])
    return kin


def _with_guides(heads, rel, html_, kin=None, skin=None) -> str:
    """一覧ページなら、見出し（h1）と最初の説明文のすぐ下に、該当する選び方ガイドへのリンクを入れる"""
    parts = rel.split("/")
    if parts[0] in ("item", "guide", "index.html") or parts[-1] != "index.html" or rel.startswith("kaden/model/"):
        return html_  # 型番ページ（/kaden/model/）は、その型番の消耗品に関係するガイドを models.py が自分で出す
    if '<div class="forms">' in html_:  # 種類ごとのページは、その種類のガイドを自分で出す
        return html_
    top = parts[0]
    if top == "use" and len(parts) == 3:  # 用途別ページ：その用途のカテゴリのガイド
        top = next((u["category"] for u in USES if u["id"] == parts[1]), top)
    gs = _guides_for(heads, top)
    if not gs and kin and top in kin:  # ガイドの無いカタログ：同じ形（同じ種類の商品）のカタログのガイドを受け継ぐ
        got = {g["slug"]: g for k in kin[top] for g in _guides_for(heads, k)}
        gs = sorted(got.values(), key=lambda g: (not g["main"], g["slug"]))[:3]
    if not gs and skin and top in skin:  # それでも無ければ、同じ種類（乾電池・紙パックなど）のカタログに向けたガイドを受け継ぐ
        grp, sibs = skin[top]
        got = {g["slug"]: g for k in sibs for g in _guides_for(heads, k) if g["tag"] in (grp, "howto")}
        gs = sorted(got.values(), key=lambda g: (not g["main"], g["slug"]))[:3]
    bar = _guide_bar(gs, "../" * (len(parts) - 1))
    if rel == "battery/index.html" and _SITE.get("recall_on") and (SITE_DIR / "recall/battery/index.html").exists():  # BACKLOG 0recall：モバイルバッテリーのリコール一覧へ
        bar += ('<p class="muted small"><a href="../recall/battery/">モバイルバッテリーのリコール情報（消費者庁リコール情報サイトから） ›</a>'
                ' 手持ちの品が対象かどうかは、公式の案内で型番・ロットを確かめてください。</p>')
    sib = re.search(r'<h2>[^<]*のほかの商品</h2><ul class="mxs sibs">', html_) if bar and len(parts) == 3 else None
    if sib:  # カタログの商品ページ：「今日の答え」を押し下げないよう、同じシリーズのほかの商品の手前に出す
        return html_[:sib.start()] + bar + html_[sib.start():]
    if bar and design.LEAD in html_:  # 先頭に「きょうの最安」などがあるページは、決めた場所に入れる
        return html_.replace(design.LEAD, design.LEAD + bar, 1)
    m = re.search(r"</h1>\s*<p[ >].*?</p>", html_, flags=re.S) if bar else None
    return html_[:m.end()] + bar + html_[m.end():] if m else html_


def fold_toc(parts) -> str:
    """長いページの目次。parts は [(アンカー, 大きな見出し, [(アンカー, 中の見出し)])]。
    中の見出しがある行はたたんでおき、タップで開く（スマホで目次だけが長くならないように）"""
    rows = ""
    for a, name, subs in parts:
        if len(subs) > 1:
            rows += (f'<details><summary>{e(name)}<span class="muted small">{len(subs)}</span></summary><p class="subtoc"><a href="#{a}">{e(name)}の先頭へ</a>'
                     + "".join(f'<a href="#{b}">{e(x)}</a>' for b, x in subs) + '</p></details>')
        else:
            rows += f'<a class="tl" href="#{a}">{e(name)}</a>'
    return f'<nav class="ftoc" id="toc" aria-label="目次"><b>目次</b><p class="muted small">見たいジャンルをタップすると、その場所へ移動します。</p>{rows}</nav>'


def _with_toc(rel, html_, cat_ids) -> str:
    """見出しが 3 つ以上ある長い一覧ページのうち、目次がまだ無いものに、見出しから作った目次を入れる。

    対象は、カテゴリ・用途別・週次まとめ・型番の対応表など。商品ごとのページ（カタログの下）と記事・固定ページは除く
    """
    parts = rel.split("/")
    if (parts[-1] != "index.html" or len(parts) < 2 or parts[0] in ("item", "guide", "about", "operator", "privacy", "search", "calc")
            or (len(parts) == 3 and parts[0] not in cat_ids | {"use", "weekly"} and parts[1] != "taiou") or re.search(r'class="(?:subtoc|toc|ftoc|forms)"', html_)):
        return html_
    a, b = html_.find("</h1>"), html_.find("</main>")
    if a < 0 or b < 0:
        return html_
    a += 5
    body = html_[a:b]
    if body.count("<tr") + body.count("<li") + 4 * body.count("<figure") < 40:
        return html_
    tags, chips = (r"h[23]" if parts[0] == "weekly" else r"h2"), []

    def mark(m):
        attrs, text = m.group(2), re.sub(r"<[^>]+>", "", m.group(3)).strip()
        if "mhead" in attrs:  # 型番の入力欄の見出し
            return m.group(0)
        text = re.sub(r"の最安単価の推移（.*?）$", "", text)
        short = re.sub(r"（[^（）]{16,}）", "", text) or text
        i = re.search(r'id="([^"]+)"', attrs)
        k = i.group(1) if i else f"t{len(chips) + 1}"
        chips.append((k, short))
        return m.group(0) if i else f'<{m.group(1)} id="{k}"{attrs}>{m.group(3)}</{m.group(1)}>'
    body = re.sub(rf"<({tags})([^>]*)>(.*?)</\1>", mark, body, flags=re.S)
    if len(chips) < 3:
        return html_
    nav = ('<nav class="subtoc" id="toc" aria-label="このページの目次">' + "".join(f'<a href="#{k}">{x}</a>' for k, x in chips) + '</nav>')
    if design.LEAD in body:
        return html_[:a] + body.replace(design.LEAD, nav, 1) + html_[b:]
    lead = re.match(r'\s*(?:<p[ >].*?</p>)?\s*(?:<nav class="gbar".*?</nav>)?', body, flags=re.S)
    return html_[:a] + body[:lead.end()] + nav + body[lead.end():] + html_[b:]


def _guide_card(g, pre="") -> str:
    """選び方ガイドのカード：写真（無ければ小さな絵文字）・分類のタグと公開日・タイトル・説明（2行まで）"""
    pic = (f'<img src="{e(g["img"])}" alt="" width="64" height="64" loading="lazy" decoding="async">' if g.get("img")
           else f'<span class="gemo" aria-hidden="true">{g["emoji"]}</span>')
    date = f'<time datetime="{e(g["date"])}">{e(g["date"].replace("-", "."))}</time>' if g.get("date") else ""
    return (f'<a class="card gcard" href="{pre}{g["slug"]}/index.html"><span class="gpic">{pic}</span>'
            f'<div class="gmain"><p class="gmeta"><span class="gtag gt-{g["tag"]}">{e(GUIDE_TAGS[g["tag"]])}</span>{date}</p>'
            f'<h3>{e(g["title"])}</h3><p class="gdesc">{e(g["desc"])}</p></div></a>')


def _picks_html(conf, cat, kind, xs, depth, h=2) -> str:
    """選び方ガイドの基準で選んだ候補（dealtracker/picks.py の条件のセット）。条件に合う出品が無ければ空"""
    sel = picksm.select(cat["id"], kind, xs)
    if not sel:
        return ""
    r = "../" * depth
    out = ""
    for st, ps in sel:
        rows = ""
        for i, x in enumerate(ps, 1):
            it = x["it"]
            rows += (f'<tr><td class="rank r{min(i, 4)}">{i}</td><td class="thumb">{thumb(it, depth, 48)}</td>'
                     f'<td class="nm"><a href="{r}item/{slug(it["item_code"])}/index.html">{e(keep_tori(it["name"], 60, shorten_name))}</a>'
                     f'<div class="muted small">{shop_html(it["shop"])}{"" if it["postage_included"] else " ・送料別"} {_tori(it["name"])}</div></td>'
                     f'<td class="num" data-l="価格">{yen(it["last_price"])}</td><td class="num" data-l="{e(cat["unit_label"])}">{unit_fmt(x["up"])}</td></tr>')
        out += (f'<h{h + 1} id="{st["id"]}">{e(st["title"])}</h{h + 1}>'
                f'<p class="small">{e(st["why"])}（<a href="{r}guide/{st["guide"]}/index.html">選び方ガイド：{e(st["sec"])}</a>）</p>'
                f'<div class="tablewrap"><table class="list hubt"><thead><tr><th class="rank">順</th><th class="thumb"></th><th>商品</th>'
                f'<th>価格</th><th>{e(cat["unit_label"])}</th></tr></thead><tbody>{rows}</tbody></table></div>')
    return (f'<section class="picks"><h{h} id="picks-{kind}">選び方ガイドの基準で選んだ候補</h{h}>'
            f'<p class="muted small">選び方ガイドに書いた基準（{e(picksm.BASIS.get(cat["id"], "容量・規格"))}）だけで条件を決め、条件に合う出品を{e(cat["unit_label"])}が安い順に、'
            f'同じ製品は1件にまとめて最大3件ずつ並べています。当サイトは商品を使っておらず、商品の評価はしていません（並びは単価の順だけです）。'
            f'規格をメーカー公式サイトで確かめられた型番だけを候補にしているため、下の容量ごとの表にはこれより単価が安い出品が載っていることがあります。'
            f'価格は記録した時点のもので（<a href="{r}about/data/index.html">価格の取り方</a>）、仕様・価格は販売ページでご確認ください。</p>{out}</section>')


def _cheap(cat, xs, n: int) -> list:
    """単価が安い順に n 件（写真があり、容量がわかる出品だけ。同じ型番は 1 件にまとめる）"""
    out, seen = [], set()
    for x in sorted([x for x in xs if x["up"] and x["it"]["image_url"]], key=lambda x: x["up"]):
        k = amazon_kw(x["it"]["name"])
        if k not in seen:
            seen.add(k)
            out.append(x)
        if len(out) == n:
            break
    return out


def _answer(con, cat, xs, today: str, depth: int, kind: str = "all") -> str:
    """ガジェットの一覧ページの先頭の「きょうの最安」（単価がいちばん安い出品と、2・3 番目）"""
    top = _cheap(cat, xs, 3)
    if not top:
        return ""
    r, unit = "../" * depth, cat["unit_label"].removeprefix("円/")

    def row(x):
        it = x["it"]
        return {"img": it["image_url"], "name": shorten_name(it["name"], 48), "href": f'{r}item/{slug(it["item_code"])}/index.html',
                "per": unit_fmt(x["up"]), "unit": unit, "total": yen(it["last_price"]), "shop": it["shop"],
                "free": bool(it["postage_included"]), "url": it["affiliate_url"]}
    since = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=90)).strftime("%Y-%m-%d")
    pts = [(h["date"], h["min_price"]) for h in dbm.history(con, top[0]["it"]["item_code"], since)]
    main = row(top[0])
    # 候補へのリンクは文中で 20px しか押せないので、600px 以下は a.pklink（CSS）で上下 7px 足して 32px 以上にする
    main["lines"] = [f'容量・本数・出力は商品名から読み取っています。メーカーと仕様は販売ページで確認してください。'
                     + (f'規格を確かめた型番だけで選ぶなら<a class="pklink" href="#picks-{kind}">選び方ガイドの基準で選んだ候補</a>へ。' if picksm.select(cat["id"], kind, xs) else "")]
    return design.answer(main, [row(x) for x in top[1:]], design.spark(pts, "この商品の価格の推移"),
                         design.when([x["it"]["last_seen"] for x in top]))  # 価格を取った日時


TREND_DESC = "最安の単価の推移も、毎日の記録からグラフで出しています。"  # 推移のグラフがあるページの description に足す
_MODEL = re.compile(r"(?<![A-Za-z0-9])[A-Z0-9][A-Za-z0-9.]*-[A-Za-z0-9.\-/]*[A-Za-z0-9]")
_NOT_MODEL = re.compile(r"(?i)^(?:usb|type|micro|uhs|pcie|ddr|gen|sdxc|sdhc|ps[345]|m\.2|wi-?fi|bd-r|dvd|cd-r|li-)|\d(?:gb|tb|mah|wh|w|v|a|mb/s|gbps|mm|cm|m)$")


_WORD = re.compile(r"(?:\d{1,3}(?:,\d{3})+|[0-9A-Za-z.&;#\-])+")  # 途中で切らない語（英数字の続き。「7,000」の桁区切りや「&amp;」も 1 語）


_KANA_KANJI = (re.compile(r"[ァ-ヺー]"), re.compile(r"[一-龯々]"))  # 途中で切らない連なり（片仮名・漢字）
_CLOSE = set(OPEN_BRACKETS.values()) | {")"}


def cut_name(name: str, limit: int) -> str:
    """shorten_name と同じく装飾を除いて limit 字に切る。ただし英数字（容量・型番・数字）の途中では切らず、その語の前で切る
    （「10000mAh」が「100…」になるのを避ける。前で切ると半分より短くなる長い語だけは、従来どおり途中で切る）"""
    full = shorten_name(name, 1000)
    s = shorten_name(name, limit)
    if s == full or not s.endswith("…"):
        return s
    t = s[:-1]
    w = next((m for m in _WORD.finditer(full) if m.start() < len(t) < m.end()), None)
    if w:
        u = t[:w.start()].rstrip(" ・(（/-,:：、")
        if len(u) >= limit // 2:
            t = u
    elif len(t) < len(full):  # 片仮名・漢字の語の途中（「ワイヤレスイヤホ…」）なら、その連なりの前で切る（短くなりすぎるときは切らない）
        k = next((r for r in _KANA_KANJI if r.match(t[-1]) and r.match(full[len(t)])), None)
        if k:
            i = len(t)
            while i > 0 and k.match(t[i - 1]):
                i -= 1
            while i > 0 and t[i - 1] in "0123456789.":  # 「4台同時充」「3ポート」の数字も一緒に外す（数字だけ残さない）
                i -= 1
            u = t[:i].rstrip(" ・(（/-,:：、")
            if len(u) >= limit * 2 // 3:
                t = u
    st = open_brackets(t)
    if st and not re.search(r"\d", t[st[0][0]:]):  # 数字の無い括弧（「Verbatim(バーベイタム)」の読みなど）の途中で切れるなら、括弧ごと省いて後ろの語を出す
        i, depth = st[0][0], 0
        for k in range(i, len(full)):
            depth += (full[k] in OPEN_BRACKETS) - (full[k] in _CLOSE)
            if not depth:
                return cut_name(f"{full[:i].rstrip()} {full[k + 1:].lstrip()}", limit)
    return close_cut(t, limit)  # 容量・出力などの入った括弧は、切ったところで閉じる


def item_title(name: str, limit: int = 39) -> str:  # 39 字：定型句「 最安値・価格推移」（9 字）を足して 48 字に収まる（BACKLOG 0seo）
    """商品ページの title に出す名前。型番で検索されるので、長い商品名を切ると型番が消えるときは、型番を先頭に出す（型番が読み取れない名前は、そのまま切る）"""
    s = cut_name(name, limit)
    full = shorten_name(name, 1000)
    m = _model_of(name)
    if s == full or not m or m in s:
        return s
    rest = cut_name(" ".join(full.replace(m, " ").split()), max(8, limit - len(m) - 1))  # 型番の長さの分だけ短くして、上限を超えないように
    return f"{m} {rest}"


def _model_of(name: str) -> str:
    """商品名の中の最初の型番（読み取れなければ空）"""
    return next((m for m in _MODEL.findall(shorten_name(name, 1000))
                 if len(m) >= 7 and re.search(r"[A-Z]", m) and re.search(r"\d", m) and not _NOT_MODEL.search(m)), "")


_MODEL_WORD = re.compile(r"^(?=.*[A-Z])(?=.*\d)[A-Z0-9][A-Z0-9.\-]{5,}[A-Z0-9]$")  # 型番らしい語（大文字と数字、7 字以上。ハイフンが無いものも）
_COLORS = ("ライトブルー", "ブラック", "ホワイト", "シルバー", "ピンク", "ブルー", "グレー", "レッド", "グリーン", "イエロー",
           "ゴールド", "ネイビー", "パープル", "ベージュ", "オレンジ", "ブラウン")
_SERIES = ("Extreme PRO", "Extreme", "Ultra", "高耐久", "Apple Watch", "Slim", "Pro", "Max", "Mini", "Plus")  # 型番が名前に無い出品を分ける、シリーズ名


_SHOP_WORDS = re.compile(r"\s*(?:Yahoo!ショッピング店|ヤフーショッピング店|Yahoo!?店|ヤフー店|公式ストア|楽天市場店|\.co\.jp$)\s*")


def _shop_short(shop: str) -> str:
    """title に出す店名。どの店にも付く語を省く（「Anker 公式ストア ヤフー店」→「Anker」）"""
    return " ".join(_SHOP_WORDS.sub(" ", shop).split())


def _dedup_words(name: str) -> str:
    """前の語にもう含まれている語を外す（「スティック型SSD SSD 外付け」→「スティック型SSD 外付け」）"""
    kept: list[str] = []
    for w in shorten_name(name, 1000).split():
        if not (len(w) >= 2 and any(w.lower() in k.lower() for k in kept)):
            kept.append(w)
    return " ".join(kept)


def _fit_title(name: str, budget: int) -> str:
    """区別の語（店名・型番など）を括弧で足すときの名前。括弧が長くて名前が 20 字より短くなるときは、
    名前の重複語を外してから切り、題名を 48 字に収める（名前は 12 字までは残す）"""
    if budget >= 20:
        return item_title(name, budget)
    return item_title(_dedup_words(name), max(12, budget))


def _item_titles(enriched, same: set) -> dict:
    """商品ページの title の名前（item_code → 名前）。同じ名前は店の名前で区別し、同じ店の同じ名前（容量・色・型番違いの出品）は
    容量・型番・色（最後は送料込・送料別）のうち出品ごとに違うもので区別する（検索結果で同じ題名が並ばないように。BACKLOG 0seo）。
    商品名がまったく同じなど、それで分けられない組はそのままにする。足す語の分だけ商品名を短くして、題名を長くしない"""
    out, groups, shops = {}, {}, {}
    for x in enriched:  # title に出す店名は、どの店にも付く語（「Yahoo!店」「公式ストア」など）を省く。同じ名前の組で区別できなくなるなら元のまま
        shops.setdefault(item_title(x["it"]["name"]), []).append(x["it"]["shop"])
    short = {n: {sh: _shop_short(sh) for sh in v} for n, v in shops.items()}
    short = {n: (m if len(set(m.values())) == len(m) and all(m.values()) else {sh: sh for sh in m}) for n, m in short.items()}
    for x in enriched:
        it = x["it"]
        n = item_title(it["name"])
        sh = short[n][it["shop"]]
        out[it["item_code"]] = f'{_fit_title(it["name"], 39 - len(sh) - 2)}（{sh}）' if n in same else n  # 店名の括弧の分だけ名前を短くする
        groups.setdefault(out[it["item_code"]], []).append(x)
    for xs in groups.values():
        if len(xs) < 2:
            continue
        words = [{w.strip(".-") for w in re.split(r"[^A-Za-z0-9.\-]+", shorten_name(x["it"]["name"], 1000))} for x in xs]
        models = [[w for w in sorted(ws) if _MODEL_WORD.match(w) and not _NOT_MODEL.search(w)] for ws in words]
        cap = [(lambda c: "" if c == "-" else c)(capacity_label(x["it"]["capacity_gb"], x["it"]["mah"], x["cat"]["metric"])) for x in xs]
        mod = [next((m for m in ms if sum(m in o for o in models) == 1), "") for ms in models]
        col = [next((c for c in _COLORS if c in x["it"]["name"]), "") for x in xs]
        wat = [f'{x["it"]["watts"]:g}W' if x["it"]["watts"] and x["cat"]["metric"] != "w" else "" for x in xs]
        ser = [next((c for c in _SERIES if re.search(rf"(?<![A-Za-z]){re.escape(c)}(?![A-Za-z])", x["it"]["name"])), "") for x in xs]
        pos = ["送料込" if x["it"]["postage_included"] else "送料別" for x in xs]  # 同じ店が同じ名前で送料込と送料別の 2 つを出しているとき
        for keys in ((cap,), (mod,), (col,), (cap, col), (cap, mod), (wat,), (ser,), (cap, ser), (pos,)):
            extra = [" ".join(k[i] for k in keys) for i in range(len(xs))]
            if all(all(k[i] for k in keys) for i in range(len(xs))) and len(set(extra)) == len(xs):
                break
        else:
            continue  # 分けられない（商品名がまったく同じなど）
        for x, ex in zip(xs, extra):
            it = x["it"]
            shop = short[item_title(it["name"])][it["shop"]] + "・" if item_title(it["name"]) in same else ""
            n = _fit_title(it["name"], 39 - len(shop) - len(ex) - 2)
            out[it["item_code"]] = f'{n}（{shop}{ex}）'
    for x in enriched:  # 型番だけの題名（ツクモなど、仕様を [] に書く店）は、種類名と商品名にあるメーカー名を前に足す（39 字以内のときだけ）
        t = out[x["it"]["item_code"]]
        if re.fullmatch(r"[A-Za-z0-9.\-/ ]+", t.split("（")[0]):
            mk = next((v for k, v in _MAKERS if k in x["it"]["name"]), "")
            pre = " ".join(w for w in (mk, kind_name(x["cat"], x["it"]["name"]) or x["cat"]["name"]) if w)
            if len(pre) + 1 + len(t) <= 39:
                out[x["it"]["item_code"]] = f"{pre} {t}"
    return out


_MAKERS = (("Western Digital", "WD"), ("ウエスタンデジタル", "WD"), ("Samsung", "Samsung"), ("SAMSUNG", "Samsung"), ("サムスン", "Samsung"),
           ("SanDisk", "SanDisk"), ("サンディスク", "SanDisk"), ("Seagate", "Seagate"), ("シーゲイト", "Seagate"), ("TOSHIBA", "東芝"), ("東芝", "東芝"),
           ("KIOXIA", "キオクシア"), ("キオクシア", "キオクシア"), ("BUFFALO", "バッファロー"), ("バッファロー", "バッファロー"))  # 商品名にあるときだけ使う


def _peer_key(x) -> tuple:
    cat, it = x["cat"], x["it"]
    return cat["id"], x["kind"], it["capacity_gb"] if cat["metric"] == "capacity" else _bucket(cat, it)


def _peers_html(x, peers: dict) -> str:
    """商品ページの下に出す、同じ容量（容量帯）のほかの商品。安い 4 つと、単価の順で次に並ぶ 4 つ（どの商品にもリンクが付くように）"""
    cat, k = x["cat"], _peer_key(x)
    if not x["up"] or k[2] in (None, "その他"):
        return ""
    mine, got, ps = same_item_key(x["it"]), set(), []
    for p in peers[k]:  # 単価の安い順。同じ型番の別の店と、同じ型番の 2 件目からは外す
        pk = same_item_key(p["it"])
        if p is x or (pk != mine and pk not in got):
            got.add(pk)
            ps.append(p)
    xs = {p["it"]["item_code"]: p for p in [p for p in ps if p is not x][:4] + _around(ps, next(i for i, p in enumerate(ps) if p is x), 4)}
    if not xs:
        return ""
    label = capacity_label(k[2], None) if cat["metric"] == "capacity" else k[2]
    kind = next((c for c in cat.get("kinds", []) if c["id"] == x["kind"]), None)
    up = f'{cat["id"]}/{kind["id"]}/' if kind else f'{cat["id"]}/'
    return (f'<h2>{e(kind["name"] if kind else cat["name"])} {e(str(label))}のほかの商品（単価の安い順）</h2><ul class="mxs sibs peers">'
            + "".join(f'<li><a href="../{slug(p["it"]["item_code"])}/index.html">{e(shorten_name(p["it"]["name"], 44))}'
                      f'<span>{yen(p["it"]["last_price"])}・{unit_fmt(p["up"])}{e(cat["unit_label"])}</span></a></li>'
                      for p in sorted(xs.values(), key=lambda p: p["up"]))
            + f'</ul><p class="small"><a href="../../{up}index.html">{e(kind["name"] if kind else cat["name"])}をすべて比べる ›</a></p>')


def _size(cat, it) -> float:
    return (it["mah"] if cat["metric"] == "mah" else it["capacity_gb"]) or 0


def _peer_kind(x):
    """容量の近い商品を選ぶときの種類。種類の比較から外した商品（kind_rules の kind: null。SSD の換装キットなど）は、
    外すきまりを飛ばして当てはまる種類（換装キットなら 2.5インチ SATA）とし、同じ種類の商品と相互にリンクする
    （換装キットどうしの 2 ページだけがリンクし合い、被リンクが 1 本だった）"""
    if x["kind"] is not None:
        return x["kind"]
    return spec_kind({"kind_rules": [r for r in x["cat"].get("kind_rules", []) if r["kind"] is not None]}, x["it"]["name"])


def _same_model_html(x, models: dict) -> str:
    """商品ページの下に出す、同じ型番・同じ容量の別の出品（ほかの店など）。安い順に 6 つまで（自分がその外なら、並びで次の出品も）。型番が読み取れない商品は空"""
    k = same_item_key(x["it"])
    xs = models.get(k, [])
    i = next((i for i, p in enumerate(xs) if p is x), None)   # 検索に出さない重複の出品（hidden）は xs に入っていない
    got = {p["it"]["item_code"]: p for p in [p for p in xs if p is not x][:5] + (_around(xs, i, 1) if i is not None else [])}
    if k[0] != "m" or not got:
        return ""
    return (f'<h2>同じ型番（{e(model_no(x["it"]["name"]))}）の別の出品（安い順）</h2><ul class="mxs sibs peers">'
            + "".join(f'<li><a href="../{slug(p["it"]["item_code"])}/index.html">{e(p["it"]["shop"])}：{e(cut_name(p["it"]["name"], 40))}'
                      f'<span>{yen(p["it"]["last_price"])}・{"送料込" if p["it"]["postage_included"] else "送料別"}</span></a></li>'
                      for p in sorted(got.values(), key=lambda p: p["it"]["last_price"]))
            + '</ul>')


def _near_size_html(x, enriched) -> str:
    """同じ容量のほかの商品が無い商品のページに出す、同じ種類で容量の近い商品（4 倍・4 分の 1 まで。近い順に選び、容量の順に並べる）"""
    cat, mine = x["cat"], _size(x["cat"], x["it"])
    if not mine or not x["up"]:
        return ""
    far = lambda p: abs(math.log2(_size(cat, p["it"]) / mine))
    pk = _peer_kind(x)
    pool = [p for p in enriched if p is not x and p["cat"] is cat and p["kind"] in {x["kind"], pk} and p["up"] and _size(cat, p["it"])]
    xs, got = [], {same_item_key(x["it"])}
    for p in sorted(pool, key=lambda p: (round(far(p), 2), p["up"])):
        k = same_item_key(p["it"])
        if far(p) <= 2 and k not in got:
            got.add(k)
            xs.append(p)
    if not xs:
        return ""
    kind = next((c for c in cat.get("kinds", []) if c["id"] == pk), None)
    name = kind["name"] if kind else cat["name"]
    up = f'{cat["id"]}/{kind["id"]}/' if kind else f'{cat["id"]}/'
    return (f'<h2>{e(_dim(cat))}が近い{e(name)}</h2><ul class="mxs sibs peers">'
            + "".join(f'<li><a href="../{slug(p["it"]["item_code"])}/index.html">{e(cut_name(p["it"]["name"], 44))}'
                      f'<span>{e(capacity_label(p["it"]["capacity_gb"], p["it"]["mah"], cat["metric"]))}・{yen(p["it"]["last_price"])}・{unit_fmt(p["up"])}{e(cat["unit_label"])}</span></a></li>'
                      for p in sorted(xs[:6], key=lambda p: (_size(cat, p["it"]), p["up"])))
            + f'</ul><p class="small"><a href="../../{up}index.html">{e(name)}をすべて比べる ›</a></p>')


def _few_linked(enriched) -> dict:
    """検索に出る商品ページからのリンクが 1 本以下の商品を、どの商品のページに足すか（item_code → 足す商品）。
    足す先は、同じ種類で容量が近い（4 倍・4 分の 1 まで）、検索に出る商品 2 つ（容量が同じくらいなら単価の近い順）"""
    shown = [x for x in enriched if not x["thin"]]
    to = {x["it"]["item_code"]: set(re.findall(r'href="\.\./([^/"]+)/index\.html"', x["rel"])) for x in shown}
    n: dict = {}
    for v in to.values():
        for s in v:
            n[s] = n.get(s, 0) + 1
    out: dict = {}
    for x in shown:
        code, cat = x["it"]["item_code"], x["cat"]
        mine, key = slug(code), same_item_key(x["it"])
        if n.get(mine, 0) > 1 or not x["up"] or not _size(cat, x["it"]):
            continue
        far = lambda p: abs(math.log2(_size(cat, p["it"]) / _size(cat, x["it"])))
        kinds = {x["kind"], _peer_kind(x)}
        pool = [p for p in shown if p["cat"] is cat and p["kind"] in kinds and p["up"] and _size(cat, p["it"]) and far(p) <= 2
                and same_item_key(p["it"]) != key and mine not in to[p["it"]["item_code"]]]
        for p in sorted(pool, key=lambda p: (round(far(p), 2), abs(math.log2(p["up"] / x["up"])), p["it"]["item_code"]))[:2]:
            out.setdefault(p["it"]["item_code"], []).append(x)
    return out


def _close_html(x, xs: list) -> str:
    """商品ページの下に出す、容量の近い商品（_few_linked が選んだもの。単価は離れていることもあるので、見出しでは近いと書かない）"""
    if not xs:
        return ""
    cat = x["cat"]
    # 種類の比較から外した商品（換装キットなど）が混じるときは、種類の名前ではなくカテゴリの名前で書く
    kind = next((c for c in cat.get("kinds", []) if c["id"] == x["kind"] and all(p["kind"] == x["kind"] for p in xs)), None)
    return (f'<h2>{e(_dim(cat))}が近い、ほかの{e(kind["name"] if kind else cat["name"])}</h2><ul class="mxs sibs peers">'
            + "".join(f'<li><a href="../{slug(p["it"]["item_code"])}/index.html">{e(cut_name(p["it"]["name"], 44))}'
                      f'<span>{e(capacity_label(p["it"]["capacity_gb"], p["it"]["mah"], cat["metric"]))}・{yen(p["it"]["last_price"])}・{unit_fmt(p["up"])}{e(cat["unit_label"])}</span></a></li>'
                      for p in sorted(xs, key=lambda p: p["up"])) + '</ul>')


def _md(day: str) -> str:
    return f"{int(day[5:7])}月{int(day[8:10])}日"


def _item_desc(x, st, days: int, today: str, title: str = "") -> str:
    """商品ページの説明文。検索結果に出るので、その日の値段・単価・記録した中での最安を書く（days は値段を記録した日の数）。
    120 字を超えるときだけ、名前を title の名前（型番を先頭に出し、容量・型番・色の区別の語を添えたもの）にし、それでも長ければ型番を残して縮める"""
    it = x["it"]
    per = f'（{unit_fmt(x["up"])}{x["cat"]["unit_label"]}）' if x["up"] else ""
    low = f'記録した{days}日分の中での最安は{yen(st["min"])}。' if st and days >= THIN_DAYS else ""
    rest = f'の価格は{_md(today)}時点で{yen(it["last_price"])}{per}。{low}毎日の価格の推移をグラフで見られます。'
    name = cut_name(it["name"], 50)  # 数字・型番の途中では切らない
    if len(name) + len(rest) == 121:  # 1 字だけ超えるときは、短い title の名前に替えずに 1 字短く切る（「S1000 (1000W…)」の機種名・出力を残す）
        name = cut_name(it["name"], len(name) - 1)
    model = _model_of(it["name"])
    m = re.match(r"^(.*?)(（[^（）]*）)$", title) if title and title != item_title(it["name"]) else None
    if m and not all(w in name for w in m.group(2)[1:-1].split("・")):  # title に区別の括弧（店名・容量・型番・色）が付く商品は、
        # 区別の語が切った名前に無ければ、description にも括弧を残す（名前は 50 字まで、120 字に収まる分）
        return f'{item_title(it["name"], min(50, max(20, 120 - len(rest) - len(m.group(2)))))}{m.group(2)}{rest}'
    if title and (len(name) + len(rest) > 120 or (name != shorten_name(it["name"], 1000) and model and model not in name)):  # 切って型番が消えるときも title の名前（型番が先頭）にする
        name = title
        if len(name) + len(rest) > 120:
            m = re.match(r"^(.*?)(（[^（）]*）)$", title)  # 区別の括弧書きは残し、名前の部分だけ縮める
            base, ex = (m.group(1), m.group(2)) if m else (title, "")
            name = item_title(base, max(20, 120 - len(rest) - len(ex))) + ex if len(base) > 20 else title
    return f'{name}{rest}'


_GUIDE_METRICS = ("capacity", "mah", "wh", "w")  # 1 台ごとに買うもの。ディスク・充電池は枚数・本数で値段が変わるので、値段の目安は出さない


def _price_groups(cat, xs) -> dict:
    """{容量（容量帯）: 値段の安い順}。出品が 3 つ以上ある区分だけ（1〜2 つでは目安にならない）"""
    out: dict = {}
    for x in xs:
        k = _peer_key(x)[2]
        if x["up"] and k not in (None, "その他"):
            out.setdefault(k, []).append(x["it"]["last_price"])
    return {k: sorted(out[k]) for k in sorted(out, key=_group_order) if len(out[k]) >= 3}


def _price_desc(cat, xs, today: str) -> str:
    """説明文に入れる「1TBは19,800円から」（出品の多い 2 区分）"""
    gs = _price_groups(cat, xs) if cat["metric"] in _GUIDE_METRICS else {}
    top = sorted(sorted(gs, key=lambda k: -len(gs[k]))[:2], key=_group_order)
    if not top:
        return ""
    lab = lambda k: capacity_label(k, None) if cat["metric"] == "capacity" else k
    return f'{_md(today)}の最安は' + "、".join(f"{lab(k)}が{yen(gs[k][0])}" for k in top) + "。"


def _price_guide(cat, cols: list, today: str, name: str = "") -> str:
    """「SSD いくら」への答え：容量ごとの値段の目安（いちばん安い値段と、真ん中の値段）。cols は [(種類の名前, 出品)]。種類が 1 つなら件数も出す"""
    if cat["metric"] not in _GUIDE_METRICS:
        return ""
    gs = [(n, _price_groups(cat, xs)) for n, xs in cols]
    gs = [(n, g) for n, g in gs if g]
    keys = sorted({k for _, g in gs for k in g}, key=_group_order)
    if len(keys) < 2:
        return ""
    lab = lambda k: e(str(capacity_label(k, None) if cat["metric"] == "capacity" else k))
    mid = lambda v: yen(int(statistics.median(v)))
    if len(cols) == 1:
        head = "<th>いちばん安い値段</th><th>真ん中の値段</th><th>出品数</th>"
        rows = "".join(f'<tr><td>{lab(k)}</td><td class="num"><b>{yen(g[k][0])}</b></td><td class="num">{mid(g[k])}</td><td class="num">{len(g[k])}</td></tr>'
                       for _, g in gs for k in keys)
    else:
        head = "".join(f"<th>{e(n)}</th>" for n, _ in gs)
        rows = "".join(f"<tr><td>{lab(k)}</td>" + "".join(
            f'<td class="num"><b>{yen(g[k][0])}</b></td>' if k in g else '<td class="num muted">―</td>' for _, g in gs) + "</tr>"
            for k in keys)
    return (f'<h2 id="nedan">{e(name or cat["name"])}の値段の目安（{_dim(cat)}ごと）</h2>'
            f'<p class="muted small">{_md(today)}に記録している出品の、いちばん安い値段{"と真ん中の値段（中央値）" if len(cols) == 1 else ""}です。出品が3つ以上ある{_dim(cat)}だけを載せています。送料別の出品も含みます。</p>'
            f'<div class="tablewrap"><table class="list nedan"><thead><tr><th>{_dim(cat)}</th>{head}</tr></thead><tbody>{rows}</tbody></table></div>')


def _use_links(cat, uses) -> str:
    """カテゴリページ（/microsd/ など）の「用途で選ぶ」：そのカテゴリで出した用途別のページ（depth 1 から）"""
    us = [u for u in uses if u["category"] == cat["id"]]
    return (f'<h2 id="use">用途で選ぶ</h2><ul class="guidelist">'
            + "".join(f'<li><a href="../use/{u["id"]}/index.html"><b>{e(u["short"])}</b></a>（{u["n"]}商品）</li>' for u in us)
            + '</ul>' if us else "")


# 種類ごとのページから、同じ使い方の別のカテゴリの種類へ（録画用ブルーレイ ↔ 録画用DVD。1回録画用どうし・くり返し録画用どうし）
_KIND_ALT = {
    ("bd", "bd-r"): 'DVDに録画する機器なら<a class="tap" href="../../dvd/dvd-r/index.html">録画用DVD-R（1回録画用）</a>。',
    ("bd", "bd-re"): 'DVDに録画する機器なら<a class="tap" href="../../dvd/dvd-rw/index.html">録画用DVD-RW（くり返し録画用）</a>。',
    ("dvd", "dvd-r"): 'ブルーレイに録画する機器なら<a class="tap" href="../../bd/bd-r/index.html">録画用BD-R（1回録画用）</a>。',
    ("dvd", "dvd-rw"): 'ブルーレイに録画する機器なら<a class="tap" href="../../bd/bd-re/index.html">録画用BD-RE（くり返し録画用）</a>。',
}


def _kind_pages(con, conf, cat, xs, today, updated, write, uses=()) -> None:
    """種類（外付け・内蔵 M.2 など）があるカテゴリ：買う人が違うので、種類の中だけで比べる。
    一覧（/ssd/ など）は種類ごとの見出しに分けて各容量の上位だけを出し、種類ごとのページ（/ssd/m2/ など）にすべてを出す"""
    by = {k["id"]: [x for x in xs if x["kind"] == k["id"]] for k in cat["kinds"]}
    unknown = sum(1 for x in xs if x["kind"] is None)
    cards, secs, ans = "", "", ""
    for k in cat["kinds"]:
        ks = by[k["id"]]
        ups = sorted([x for x in ks if x["up"]], key=lambda x: x["up"])
        if ups:  # 見出しのすぐ下に、種類ごとのきょうの単価の最安を 1 行ずつ（/use/ と同じ design.cheapest_line。種類をまたいだ順位は付けない）
            it = ups[0]["it"]
            ans += design.cheapest_line(
                {"href": f'../item/{slug(it["item_code"])}/index.html', "name": shorten_name(it["name"], 48), "per": unit_fmt(ups[0]["up"]),
                 "unit": cat["unit_label"].removeprefix("円/"), "total": yen(it["last_price"]), "shop": it["shop"],
                 "free": bool(it["postage_included"]), "tori": bool(TORI_RE.search(it["name"]))},
                f'{k["name"]}のきょうの{_per1(cat)}あたりの最安', design.when([it["last_seen"]]))
        best = (f'<div class="cprice"><span class="muted small">最安単価</span><b>{unit_fmt(ups[0]["up"])}{e(cat["unit_label"])}</b>'
                f'<span class="small">{"・".join(t for t in (_offer_text(ups[0]["it"], cat), shop_html(ups[0]["it"]["shop"])) if t)}</span>'  # 容量・値段・送料・店
                f'<span class="small">{e(shorten_name(ups[0]["it"]["name"], 40))} {_tori(ups[0]["it"]["name"])}</span>{_asof([ups[0]["it"]["last_seen"]])}</div>') if ups else ""
        pic_it = next((x["it"] for x in ups if x["it"]["image_url"]), None)
        cards += (f'<a class="card crow" href="{k["id"]}/index.html">{_pic(pic_it["image_url"] if pic_it else "", 80)}'
                  f'<div class="cmain"><h3>{e(k["name"])}</h3><p class="muted small">{e(k["desc"])}<br>{f"{len(ks)}商品を追跡中" if ks else "現在、取得できた出品はありません"}</p></div>{best}</a>')
        tables = _grouped_tables(ks, cat, 1, limit=5, h="h3", conf=conf)
        secs += (f'<h2 id="{k["id"]}">{e(k["name"])}</h2><p class="muted small">{e(k["desc"])}</p>'
                 f'{_picks_html(conf, cat, k["id"], ks, 1, h=3)}'
                 f'{tables or "<p class=muted>まだデータがありません。</p>"}'
                 f'<p><a href="{k["id"]}/index.html">{e(k["name"])}をすべて見る（{len(ks)}商品・{e(cat["unit_label"])}の推移）</a></p>')
        trend = _cat_trend(con, cat, today, kind=k["id"])
        # 種類ごとのページは一覧からしかリンクされていなかった（被リンク 1 本）ので、同じカテゴリのほかの種類へ互いにリンクする
        sibs = "・".join(f'<a class="tap" href="../{o["id"]}/index.html">{e(o["short"])}</a>' for o in cat["kinds"] if o["id"] != k["id"])
        body = (f'{design.tag(design.genre(cat), "../../")}<h1>{e(k["name"])} 価格比較・最安値</h1>{_answer(con, cat, ks, today, 2, k["id"])}{design.LEAD}'
                f'<p>{e(k["desc"])}</p>'
                f'<p>{e(k["name"])}だけを容量ごとに、<b>{e(cat["unit_label"])}</b>が安い順に並べています（順位は各容量の中での順位です）。'
                f'ほかの種類（{sibs}）は、それぞれのページか<a class="tap" href="../index.html">{e(cat["name"])}の一覧</a>から。{_KIND_ALT.get((cat["id"], k["id"]), "")}価格は自動で毎日更新されます。</p>'
                f'{_price_guide(cat, [("", ks)], today, k["name"])}'
                f'{_picks_html(conf, cat, k["id"], ks, 2)}'
                f'{_grouped_tables(ks, cat, 2, conf=conf) or "<p class=muted>まだデータがありません。</p>"}'
                f'{trend}'
                + "".join(f'<p>用途で選ぶ：<a href="../../use/{u["id"]}/index.html">{e(u["title"])}</a></p>'
                          for u in uses if u["category"] == cat["id"] and u.get("kind") == k["id"]))
        write(f"{cat['id']}/{k['id']}/index.html",
              page(conf, f"{k['name']} 最安値{'と価格推移' if trend else 'ランキング'}｜{_per1(cat)}あたりの価格を毎日比較", body, 2,
                   f"{k['name']}の価格を容量別に比較。{_price_desc(cat, ks, today)}{cat['unit_label']}で本当に安い商品がわかります。{TREND_DESC if trend else ''}", updated,
                   [*group_trail(conf, cat), (cat["name"], f"{cat['id']}/"), (k["short"], f"{cat['id']}/{k['id']}/")],
                   ld=item_list(conf, f"{k['name']}（単価の安い順）", ks)))
    note = (f'<p class="muted small">商品名から種類を判定できなかった{unknown}商品（換装キットなど）は、どの種類にも載せていません。</p>'
            if unknown else "")
    names = "・".join(k["short"] for k in cat["kinds"])
    body = (f'{design.tag(design.genre(cat), "../")}<h1>{e(cat["name"])} 価格比較・最安値</h1>{ans}{design.LEAD if ans else ""}'
            f'<p>{e(cat["name"])}は種類（{e(names)}）によって使い道も{"1枚あたり" if cat["metric"] == "disc" else "1本あたり" if cat["metric"] == "cell" else "1GBあたり"}の相場も違うため、<b>種類ごとに分けて</b>、'
            f'{_dim(cat)}ごとに<b>{e(cat["unit_label"])}</b>が安い順に並べています（種類をまたいだ順位は付けていません）。価格は自動で毎日更新されます。</p>'
            f'<div class="clist">{cards}</div>{note}{_price_guide(cat, [(k["short"], by[k["id"]]) for k in cat["kinds"]], today)}{secs}{_use_links(cat, uses)}')
    write(f"{cat['id']}/index.html",
          page(conf, f"{cat['name']} 最安値ランキング｜種類別・{_per1(cat)}あたりの価格を毎日比較", body, 1,
               f"{cat['name']}の価格を種類（{names}）・容量別に比較。{cat['unit_label']}で本当に安い商品がわかります。", updated,
               [*group_trail(conf, cat), (cat["name"], f"{cat['id']}/")]))


def _cat_trend(con, cat, today: str, days=90, charts=3, kind=None) -> str:
    """カテゴリ一覧ページの「最安単価の推移」：容量（容量帯）ごとに、記録した出品の中での最安単価を日ごとに集計する。
    出品数の多い区分はグラフ、すべての区分は表（最初の日→最新の日）で見せる"""
    since = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=days)).strftime("%Y-%m-%d")
    keyf = (lambda r: r["capacity_gb"]) if cat["metric"] == "capacity" else (lambda r: _bucket(cat, r))
    best: dict = {}
    count: dict = {}
    per_day: dict = {}
    for r in con.execute("SELECT d.item_code, d.date, d.min_price, i.name, i.capacity_gb, i.mah FROM daily d "
                         "JOIN items i USING(item_code) WHERE i.category=? AND d.date BETWEEN ? AND ?", (cat["id"], since, today)):
        if not name_ok(cat, r["name"]):
            continue
        if kind and spec_kind(cat, r["name"]) != kind:
            continue
        up = unit_price(cat["metric"], r["min_price"], r["capacity_gb"], r["mah"])
        if not up:
            continue
        k = keyf(r)
        m = best.setdefault(k, {})
        if r["date"] not in m or up < m[r["date"]]:
            m[r["date"]] = up
        count.setdefault(k, set()).add(r["item_code"])
        per_day.setdefault(k, {}).setdefault(r["date"], set()).add(r["item_code"])
    for k, m in best.items():  # 記録を始めたばかりで取得件数が少ない日は、変化率の起点にしない
        nd = per_day[k]
        med = statistics.median(len(v) for v in nd.values())
        start = min((d for d in nd if len(nd[d]) >= med / 2), default=None)
        best[k] = {d: v for d, v in m.items() if start and d >= start}
    recent = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=3)).strftime("%Y-%m-%d")  # 最近記録が無い区分は出さない
    groups = {k: [{"date": d, "min_price": v} for d, v in sorted(m.items())] for k, m in best.items()}
    groups = {k: s for k, s in groups.items() if len(s) >= 2 and s[-1]["date"] >= recent and len(count[k]) >= 3}
    if not groups:
        return ""
    first = min(s[0]["date"] for s in groups.values())
    ndays = len({x["date"] for s in groups.values() for x in s})
    label = lambda k: capacity_label(k, None) if cat["metric"] == "capacity" else k
    md = lambda d: d[5:].replace("-", "/")
    order = sorted(groups, key=_group_order)
    rows = ""
    for k in order:
        s = groups[k]
        a, b = s[0]["min_price"], s[-1]["min_price"]
        rows += (f'<tr><td class="nm"><b>{e(str(label(k)))}</b></td><td class="num" data-l="最初の日（{e(cat["unit_label"])}）">{unit_fmt(a)}<div class="muted small">{md(s[0]["date"])}</div></td>'
                 f'<td class="num" data-l="最新の日（{e(cat["unit_label"])}）"><b>{unit_fmt(b)}</b><div class="muted small">{md(s[-1]["date"])}</div></td>'
                 f'<td class="num" data-l="変化">{(b - a) / a * 100:+.1f}%</td><td class="num" data-l="記録した出品">{len(count[k])}</td></tr>')  # 狭い画面では 1 区分を 1 枚のカードに（table.list.hubt）
    figs = ""
    for k in sorted(groups, key=lambda k: -len(count[k]))[:charts]:
        figs += (f'<h3>{e(str(label(k)))}</h3>{chart_figure(groups[k], 160, 2 if cat["metric"] == "capacity" else 0, f"図：{e(str(label(k)))}の記録した出品の中での最安（{e(cat['unit_label'])}・日ごと）")}')
    return (f'<h2 id="trend">価格推移（{e(cat["unit_label"])}の最安）</h2>'
            f'<p class="muted small">毎日の取得で記録した出品（品質の確認を通ったもの）の中での、{_dim(cat)}ごとの最安です。'
            f'記録開始（{md(first)}）から{ndays}日分（取得件数がまだ少なかった最初の日は除く）。日によって取得できた出品が違うため、細かな上下は出品の入れ替わりによることがあります。</p>'
            f'<div class="tablewrap"><table class="list hubt"><thead><tr><th>{_dim(cat)}</th>'
            f'<th>最初の日<br>（{e(cat["unit_label"])}）</th><th>最新の日<br>（{e(cat["unit_label"])}）</th><th>変化</th><th>記録した出品</th></tr></thead><tbody>{rows}</tbody></table></div>{figs}')


def _wh_bucket(wh):
    if wh is None:
        return "その他"
    for lim, lab in [(499, "〜499Wh"), (999, "500〜999Wh"), (1999, "1,000〜1,999Wh")]:
        if wh <= lim:
            return lab
    return "2,000Wh以上"


_WH_ORDER = ["〜499Wh", "500〜999Wh", "1,000〜1,999Wh", "2,000Wh以上"]


def _w_bucket(w):
    if w is None:
        return "その他"
    for lim, lab in [(29.9, "〜29W"), (64.9, "30〜64W"), (99.9, "65〜99W")]:
        if w <= lim:
            return lab
    return "100W以上"


_W_ORDER = ["〜29W", "30〜64W", "65〜99W", "100W以上"]


def _group_order(k):
    """容量・容量帯の並び順。mAh・Wh・W の区分は小さい順（文字列の順だと 1,000 が 500 より先になるため）"""
    order = _WH_ORDER + _W_ORDER + ["〜5,000mAh台", "10,000mAh前後", "15,000mAh前後", "20,000mAh前後", "25,000mAh以上", "〜999mAh", "1,000〜1,999mAh", "2,000mAh以上", "容量の表記なし"]
    return (k is None, order.index(k) if k in order else k)


# 大分類のページの title（検索の言い方に寄せる。h1・URL は変えない）。無い大分類は「○○の価格比較・最安値」
GROUP_TITLES = {
    "gadget": "SSD・microSD・HDD・モバイルバッテリー 最安値｜容量あたりの価格を毎日比較",
    "kaden": "家電 最安値｜シェーバー・電動歯ブラシ・ドライヤーの本体と替刃・フィルター・インク",
    "daily": "日用品・食品・ペット 最安値｜1杯・1本・1Lあたりの価格を毎日比較",
}


def _per1(cat: dict) -> str:
    """title 用の単位：円/GB → 1GB、円/1000mAh → 1000mAh（数字で始まらない単位には 1 を付ける）"""
    u = cat["unit_label"].removeprefix("円/")
    return u if u[:1].isdigit() else f"1{u}"


DESC_MAX = 120  # description の字数の上限（検索結果で切れない長さ）


def _fit_names(names: list, room: int, sep: str = "・", more: bool = False) -> str:
    """description 用：names を先頭から room 字に収まるだけつなぐ（名前の途中では切らない）。
    入り切らないとき（more のときは常に）、最後に「など」を付ける。1 つも入らなければ空"""
    for n in range(len(names), 0, -1):
        s = sep.join(names[:n]) + ("など" if more or n < len(names) else "")
        if len(s) <= room:
            return s
    return ""


def _main_units(cgs: list, top: int) -> str:
    """カタログの単価の単位を、使っているカタログが多い順に top 個まで：「1枚・10mL・1個あたりなど」"""
    n: dict = {}
    for cg in cgs:
        if cg.get("unit"):
            u = cg.get("per_label") or f'1{cg["unit"]}'
            n[u] = n.get(u, 0) + 1
    us = sorted(n, key=lambda u: -n[u])
    return "・".join(us[:top]) + ("あたりなど" if len(us) > top else "あたり") if us else ""


def _dim(cat) -> str:
    """区分の呼び方：SSD などは「容量」、モバイルバッテリー・ポータブル電源は「容量帯」、USB 充電器は「出力帯」、録画用ブルーレイは「1枚の容量」"""
    return {"capacity": "容量", "w": "出力帯", "disc": "1枚の容量", "cell": "1本の容量"}.get(cat["metric"], "容量帯")


def _bucket(cat, row):
    """容量帯：モバイルバッテリーは mAh、ポータブル電源は Wh（capacity_gb 列）、USB 充電器は出力 W（capacity_gb 列）で分ける"""
    if cat["metric"] == "w":
        return _w_bucket(row["capacity_gb"])
    if cat["metric"] == "cell":  # 充電池：1本の容量（capacity_gb 列、mAh）で分ける
        m = row["capacity_gb"]
        return "容量の表記なし" if not m else "〜999mAh" if m < 1000 else "1,000〜1,999mAh" if m < 2000 else "2,000mAh以上"
    if cat["metric"] == "disc":  # 録画用ブルーレイ・DVD：1枚の容量（capacity_gb 列）で分ける
        return {25: "25GB（1層）", 50: "50GB（2層）", 4.7: "4.7GB（1層）", 8.5: "8.5GB（2層）"}.get(row["capacity_gb"], "その他")
    return _wh_bucket(row["capacity_gb"]) if cat["metric"] == "wh" else _mah_bucket(row["mah"])


def _mah_bucket(mah):
    if mah is None:
        return "その他"
    for lim, lab in [(5999, "〜5,000mAh台"), (10999, "10,000mAh前後"), (15999, "15,000mAh前後"), (20999, "20,000mAh前後")]:
        if mah <= lim:
            return lab
    return "25,000mAh以上"


def _grouped_tables(xs, cat, depth, limit=20, h="h2", conf=None) -> str:
    """容量（または容量帯）ごとに、単価が安い順のランキング表を作る"""
    r = "../" * depth
    groups: dict = {}
    keyf = (lambda x: x["it"]["capacity_gb"]) if cat["metric"] == "capacity" else (lambda x: _bucket(cat, x["it"]))
    for x in xs:
        groups.setdefault(keyf(x), []).append(x)
    sections = ""
    for k in sorted(groups, key=_group_order):
        label = capacity_label(k, None) if cat["metric"] == "capacity" else k
        rows_html = ""
        rank = 0
        for x in sorted(groups[k], key=lambda x: x["up"] or 9e18)[:limit]:
            it = x["it"]
            vlabel, vcls = x["verdict"]
            if x["up"]:
                rank += 1
                rank_html = f'<td class="rank r{min(rank, 4)}">{rank}</td>'
            else:
                rank_html = '<td class="rank">-</td>'
            rows_html += (f'<tr>{rank_html}<td class="thumb">{thumb(it, depth, 48)}</td>'
                          f'<td class="nm"><a href="{r}item/{slug(it["item_code"])}/index.html">{e(keep_tori(it["name"], 60, shorten_name))}</a>'
                          f'<div class="muted small">{shop_html(it["shop"])}{"" if it["postage_included"] else " ・送料別"} {_tori(it["name"])}</div>'
                          f'{_amz_kw(conf, amazon_kw(it["name"])) if conf else ""}</td>'  # 狭い画面では 1 商品を 1 枚のカードにし、右の 4 列を 2 つずつ並べる（table.list.hubt）
                          f'<td class="num" data-l="価格">{yen(it["last_price"])}</td>'
                          f'<td class="num" data-l="{e(cat["unit_label"])}">{unit_fmt(x["up"]) if x["up"] else "-"}</td>'
                          f'<td class="num" data-l="30日最安">{yen(x["low30"])}</td>'
                          f'<td class="num" data-l="判定"><span class="badge {vcls}">{e(vlabel)}</span></td></tr>')
        sections += (f'<{h}>{e(str(label))}</{h}><div class="tablewrap"><table class="list hubt"><thead><tr><th class="rank">順位</th><th class="thumb"></th><th>商品</th>'
                     f'<th>価格</th><th>{e(cat["unit_label"])}</th><th>30日最安</th><th>判定</th></tr></thead>'
                     f'<tbody>{rows_html}</tbody></table></div>')
    return sections


def _amazon_box(conf, kw) -> str:
    """Amazonの検索結果へのリンク（価格は表示しない。規約上、APIなしでの価格表示・価格追跡は不可）"""
    tag = conf["site"].get("amazon_tag")
    if not tag or not kw:
        return ""
    url = "https://www.amazon.co.jp/s?" + urllib.parse.urlencode({"k": kw, "tag": tag})
    return (f'<div class="amz"><a class="buy" href="{e(url)}" target="_blank" rel="sponsored noopener">'
            f'Amazonの価格と比べる（{e(kw)}） ›</a>'
            f'{rakuten_link(conf, kw, "rktbtn", "楽天市場の価格と比べる")}'
            f'<p class="muted small">Amazon・楽天市場の商品は、当サイトでは価格を記録・比較していません。価格・仕様は各サイトの商品ページでご確認ください。</p></div>')


_JUNK = re.compile(r"【[^】]*】|［[^］]*］|\[[^\]]*\]|ポイント\d+倍|送料無料|あす楽|名入れ|返品種別\w|国内正規(保証)?品?")


def _name_toks(name: str) -> list:
    s = _JUNK.sub(" ", name)
    return [t for t in re.split(r"[\s　｜|()（）,，、/]+", s) if t]


def model_no(name: str) -> str:
    """商品名の中の型番（無ければ空）"""
    for t in _name_toks(name):
        u = t.upper()
        if (re.fullmatch(r"[A-Z0-9][A-Z0-9\-.]{6,}", u) and re.search(r"\d", u)
                and len(re.findall(r"[A-Z]", u)) >= 2 and ("-" in u or len(u) >= 9)
                and not re.search(r"GBPS|MB/S|MAH|^USB|^PCIE|^TYPE|^GEN|^PD\d|^WINDOWS|CPRM$", u)):
            return t
    return ""


def same_item_key(r) -> tuple:
    """店違いの同じ商品をまとめるキー：同じカテゴリ・容量で同じ型番。型番が取れない商品は item_code（別の商品をまとめない）"""
    m = model_no(r["name"])
    return ("m", r["category"], r["capacity_gb"], r["mah"], m.upper()) if m else ("c", r["item_code"])


def dedup_cheapest(rows) -> list:
    """同じ商品（same_item_key）の行を、いちばん安い 1 件だけにする。並びは元の順のまま"""
    best: dict = {}
    for i, d in enumerate(rows):
        k = same_item_key(d)
        if k not in best or d["price"] < rows[best[k]]["price"]:
            best[k] = i
    keep = set(best.values())
    return [d for i, d in enumerate(rows) if i in keep]


def amazon_kw(name: str) -> str:
    """商品名から Amazon 検索用のキーワードを作る（型番があれば型番、なければ先頭の語）"""
    m = model_no(name)
    if m:
        return m
    toks = _name_toks(name)
    seen, out = set(), []
    for t in toks:
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
        if len(out) == 5:
            break
    return " ".join(out)[:50]


def _amazon_item(conf, it) -> str:
    """商品ページ用の Amazon 検索リンク（価格は表示しない）"""
    tag = conf["site"].get("amazon_tag")
    kw = amazon_kw(it["name"])
    if not tag or not kw:
        return ""
    url = "https://www.amazon.co.jp/s?" + urllib.parse.urlencode({"k": kw, "tag": tag})
    return (f'<p class="amzlink"><a href="{e(url)}" target="_blank" rel="sponsored noopener">'
            f'Amazonの価格と比べる（{e(kw)}） ›</a><br>'
            f'{rakuten_link(conf, kw, "rktlink", "楽天市場の価格と比べる")}<br><span class="muted small">'
            f'※ Amazon・楽天市場の価格は当サイトでは記録・比較していません。検索結果が同じ商品とは限らないため、仕様をご確認ください。</span></p>')


def _uses(conf, cats, enriched, write, updated) -> list:
    """用途別ページ（uses.py の条件に合う商品を、単価が安い順に並べる）"""
    ready = []  # (用途, カテゴリ, 該当の商品)。同じカテゴリのほかの用途へのリンクに使うので、先に全部を決める
    for u in USES:
        cat = cats.get(u["category"])
        if not cat:
            continue
        xs = [x for x in enriched if x["cat"]["id"] == cat["id"] and use_match(u, x["it"])]
        if len(xs) < u.get("min_items", 3):
            continue  # 該当が少なすぎる用途は、ページを出さない
        ready.append((u, cat, xs))
    out = []
    for u, cat, xs in ready:
        tables = _grouped_tables(xs, cat, 2, limit=10, conf=conf)
        points = "".join(f"<li>{p}</li>" for p in u["points"])
        best = min((x for x in xs if x["up"]), key=lambda x: x["up"], default=None)  # 見出しのすぐ下に、条件に合う中での単価の最安を 1 行で（下の表は容量ごと）
        ans = design.cheapest_line(
            {"href": f'../../item/{slug(best["it"]["item_code"])}/index.html', "name": shorten_name(best["it"]["name"], 48), "per": unit_fmt(best["up"]),
             "unit": cat["unit_label"].removeprefix("円/"), "total": yen(best["it"]["last_price"]), "shop": best["it"]["shop"],
             "free": bool(best["it"]["postage_included"]), "tori": bool(TORI_RE.search(best["it"]["name"]))},
            "条件に合う中でのきょうの最安", design.when([best["it"]["last_seen"]])) if best else ""
        sibs = [(v, ys) for v, c, ys in ready if c["id"] == cat["id"] and v["id"] != u["id"]]
        body = (f'<article class="guide"><h1>{e(u["title"])}</h1>{ans}<p>{u["lead"]}</p>'
                f'<div class="summary"><b>選ぶときのポイント</b><ul>{points}</ul></div>'
                f'<p class="note">このページは、商品名から条件に合うものを自動で選び、<b>{e(cat["unit_label"])}</b>が安い順に並べたものです。'
                f'運営者が実際に使用して選んだものではありません。商品名からの自動判定のため、条件に合わない商品が含まれる場合があります。'
                f'購入前に、販売ページで仕様をご確認ください。</p>'
                f'<p class="muted small">対象：{e(u["criteria"])}（該当 {len(xs)} 商品・各区分の上位10件を表示）</p>'
                + _amazon_box(conf, u.get("amazon_kw"))
                + f'</article>{tables}'
                + "".join(f'<p>種類で分けた一覧：<a href="../../{cat["id"]}/{k["id"]}/index.html">{e(k["name"])}の全商品と{e(cat["unit_label"])}の推移</a></p>'
                          for k in cat.get("kinds", []) if k["id"] == u.get("kind"))
                + (f'<h2>{e(cat["name"])}のほかの用途</h2><ul class="guidelist">'
                   + "".join(f'<li><a href="../{v["id"]}/index.html"><b>{e(v["short"])}</b></a>（{len(ys)}商品）</li>' for v, ys in sibs)
                   + f'<li><a href="../../{cat["id"]}/index.html">{e(cat["name"])}の全商品（単価の安い順）</a></li></ul>' if sibs else "")
                + (f'<p>あわせて読みたい：<a href="../../guide/{u["guide"]}/index.html">{e(u["guide_title"])}</a></p>' if u.get("guide") else ""))
        # パンくずの最後は短い名前（題名は「…の最安値｜1GBあたりで比較」まで入り、パンくずでは長すぎる）
        write(f"use/{u['id']}/index.html", page(conf, u["title"], body, 2, u["desc"], updated,
                                                    [*group_trail(conf, cat), (cat["name"], f"{cat['id']}/"), (u["short"], f"use/{u['id']}/")],
                                                    ld=item_list(conf, f"{u['short']}（単価の安い順）", xs)))
        pic_x = min((x for x in xs if x["up"] and x["it"]["image_url"]), key=lambda x: x["up"], default=None)
        out.append({**u, "n": len(xs), "img": pic_x["it"]["image_url"] if pic_x else ""})
    by_cat = ""
    for cat in conf["categories"]:
        lis = "".join(f'<a class="card crow" href="{x["id"]}/index.html">{_pic(x.get("img"), 80)}<div class="cmain"><h3>{e(x["title"])}</h3>'
                      f'<p class="muted small">{e(x["desc"])}</p></div><div class="cprice"><b>{x["n"]}商品</b></div></a>'
                      for x in out if x["category"] == cat["id"])
        if lis:
            by_cat += f'<h2 id="{e(cat["id"])}">{e(cat["name"])}</h2><div class="clist">{lis}</div>'
    write("use/index.html", page(conf, "用途別の最安値｜microSD・SSD・HDD・モバイルバッテリーを単価で比較",
                                 f'<h1>用途別の最安値</h1><p>使い方に合う条件で絞り込み、単価が安い順に並べています。</p>'
                                 f'{by_cat or "<p class=muted>準備中です。</p>"}',
                                 1, "ドラレコ用microSD、ノートPC対応モバイルバッテリー、PC増設用のM.2 SSD、持ち運び用のポータブルHDDなど、用途に合う条件で絞り込んで単価の安い順に比較できます。", updated,
                                 [("用途別の最安値", "use/")]))
    return out


def _weekly(con, conf, cats, deal_rows, write, updated, paged: set) -> list:
    """週次まとめ（データから機械的に生成。月〜日のISO週ごと）。生成したページの一覧を返す"""
    dates = [r["date"] for r in con.execute("SELECT DISTINCT date FROM daily ORDER BY date")]
    weeks: dict = {}
    for d in dates:
        y, w, _ = datetime.strptime(d, "%Y-%m-%d").isocalendar()
        weeks.setdefault((y, w), []).append(d)
    items = {r["item_code"]: r for r in con.execute("SELECT * FROM items")}
    out = []

    def _wname(it) -> str:  # 今は追跡していない商品はページが無いので、名前だけ出す
        nm = e(shorten_name(it["name"], 50))
        return f'<a href="../../item/{slug(it["item_code"])}/index.html">{nm}</a>' if it["item_code"] in paged else nm

    for (y, w), ds in sorted(weeks.items()):
        if len(ds) < 2:
            continue
        d0, d1 = ds[0], ds[-1]
        mon = datetime.strptime(d0, "%Y-%m-%d").date()
        mon = mon - timedelta(days=mon.isocalendar()[2] - 1)
        sun = mon + timedelta(days=6)
        label = f"{y}年第{w}週（{mon.month}/{mon.day}〜{sun.month}/{sun.day}）"
        per_item: dict = {}
        for r in con.execute("SELECT item_code, date, min_price FROM daily WHERE date BETWEEN ? AND ?", (d0, d1)):
            per_item.setdefault(r["item_code"], {})[r["date"]] = r["min_price"]
        summary, sections = "", ""
        for cat, kd in [(c, k) for c in conf["categories"] for k in (c.get("kinds") or [None])]:
            cname = kd["name"] if kd else cat["name"]  # SSD・HDD は種類ごと（種類をまたいだ最安は出さない）
            series = []
            for d in ds:
                best = None
                for code, m in per_item.items():
                    it = items.get(code)
                    if not it or it["category"] != cat["id"] or d not in m:
                        continue
                    if kd and spec_kind(cat, it["name"]) != kd["id"]:
                        continue
                    up = unit_price(cat["metric"], m[d], it["capacity_gb"], it["mah"])
                    if up and (best is None or up < best):
                        best = up
                if best:
                    series.append({"date": d, "min_price": best})
            if len(series) < 2:
                continue
            a, b = series[0]["min_price"], series[-1]["min_price"]
            diff = (b - a) / a * 100
            summary += f'<li>{e(cname)}の最安単価：{unit_fmt(a)} → <b>{unit_fmt(b)}{e(cat["unit_label"])}</b>（{diff:+.1f}%）</li>'
            sections += (f'<h3>{e(cname)}の最安単価の推移（{e(cat["unit_label"])}）</h3>'
                         f'{chart_figure(series, dec=2 if cat["metric"] == "capacity" else 0, cap=f"図：{e(cname)}の追跡商品の中での最安単価（日ごと）")}')
        drops = []
        for code, m in per_item.items():
            it = items.get(code)
            if not it or it["category"] not in cats or d0 not in m or d1 not in m:
                continue
            ch = (m[d1] - m[d0]) / m[d0] * 100
            if ch <= -5:
                drops.append((ch, it, m[d0], m[d1]))
        drops.sort(key=lambda t: t[0])
        if drops:
            trs = "".join(
                f'<tr><td class="nm">{_wname(it)}'
                f'<div class="muted small">{e(kind_name(cats[it["category"]], it["name"]) or cats[it["category"]]["name"])}</div></td>'
                f'<td class="num" data-l="{d0[5:]}">{yen(p0)}</td><td class="num" data-l="{d1[5:]}">{yen(p1)}</td><td class="num" data-l="変化"><b class="down">{ch:.1f}%</b></td></tr>'
                for ch, it, p0, p1 in drops[:8])
            sections += (f'<h2>週内の値下がり幅が大きかった商品</h2><div class="tablewrap"><table class="list hubt"><thead><tr>'
                         f'<th>商品</th><th>{d0[5:]}</th><th>{d1[5:]}</th><th>変化</th></tr></thead><tbody>{trs}</tbody></table></div>'
                         f'<p class="muted small">各商品の最安価格を、週の最初と最後の観測日で比べています。</p>')
            summary += f"<li>5%以上値下がりした商品：<b>{len(drops)}件</b></li>"
        wdeals = [d for d in deal_rows if mon.isoformat() <= d["date"] <= sun.isoformat()]
        if wdeals:
            sections += f"<h2>検知した最安値・急な値下がり</h2>{_deal_list(wdeals[:12], cats, 2, paged)}"
            summary += f"<li>30日最安値などの検知：<b>{len(wdeals)}件</b></li>"
        if not summary:
            continue
        in_progress = sun.isoformat() > d1 and d1 >= (datetime.now().date() - timedelta(days=1)).isoformat()
        note = "<p class=\"muted small\">※この週は集計の途中です。</p>" if in_progress else ""
        body = (f'<article class="guide"><h1>{e(label)} 値下がりまとめ</h1>{note}'
                f'<div class="summary"><b>今週のポイント</b><ul>{summary}</ul></div>{sections}'
                f'<p class="muted small">価格は楽天市場・Yahoo!ショッピングの公開情報から自動で記録したものです。購入前に販売ページで最新の価格をご確認ください。</p></article>')
        out.append({"slug": f"{y}-w{w:02d}", "label": label, "summary": summary, "body": body})
    for i, x in enumerate(out):  # 前後の週へのリンク（週のページどうしをつなぐ。一覧からの 1 本だけのページを無くす）
        nav = " ／ ".join(f'<a href="../{z["slug"]}/index.html">{t}{e(z["label"])}</a>'
                      for t, z in (("← 前の週：", out[i - 1] if i else None), ("次の週：", out[i + 1] if i + 1 < len(out) else None)) if z)
        body = x.pop("body").replace("</article>", f'<p class="weeknav">{nav}</p></article>' if nav else "</article>")
        write(f"weekly/{x['slug']}/index.html",
              page(conf, f"{x['label']} 値下がりまとめ", body, 2,
                   f"{x['label']}のSSD・HDD・USBメモリ・microSD・SDカード・モバイルバッテリー・ポータブル電源・USB充電器・録画用ブルーレイの最安単価の推移と、値下がり幅の大きかった商品をまとめました。", updated,
                   [("週次まとめ", "weekly/"), (f"{x['label']} 値下がりまとめ", f"weekly/{x['slug']}/")]))
    out.reverse()
    lis = "".join(f'<li><a href="{x["slug"]}/index.html"><b>{e(x["label"])} 値下がりまとめ</b></a></li>' for x in out)
    lis = lis or '<li class="muted">データが貯まり次第、毎週ここに掲載されます。</li>'
    write("weekly/index.html", page(conf, "週次まとめ｜SSD・HDD・microSDなどの最安単価の推移と値下がりした商品", f'<h1>週次まとめ</h1><p>毎週の最安単価の推移と、値下がりした商品をまとめています。</p><ul class="guidelist">{lis}</ul>',
                                    1, "SSD・HDD・USBメモリ・microSD・SDカード・モバイルバッテリー・ポータブル電源・USB充電器・録画用ブルーレイの週ごとの値下がりまとめ。", updated,
                                    [("週次まとめ", "weekly/")]))
    return out


def _taiou(conf, catalogs, write, updated) -> int:
    """全カタログ横断の「本体の型番で探す」ページ（/taiou/）。カタログの compat の型番を頭文字ごとに並べる

    型番は各カタログの対応表（メーカー公式で確認したもの）だけ。返り値は載せた型番の数（0 ならページを作らない）
    """
    from . import capsules, models
    rows = [x for cg, summ in catalogs for x in capsules.compat_index(cg, summ)]
    if not rows:
        return 0
    rows.sort(key=lambda x: (models.natural(x["body"]), x["cat"]["id"]))
    models.write_data(conf, models.entries(catalogs), write)

    # 型番の一覧は、型番の名前とリンクだけ（型番ごとの消耗品と最安は、型番のページ・種類ごとの対応表・上の入力欄で見せる。
    # 全部の表を 1 ページに出すと 2.8MB になり、Google が読む先頭 2MB を超えていた。BACKLOG 0seo）
    bodies: dict = {}
    for x in rows:
        b = bodies.setdefault(models.model_key(x["body"]), {"name": x["body"], "url": ""})
        if models.has_page(x):
            b["url"] = models.model_path(x["body"])
        elif not b["url"]:
            b["url"] = f'{x["cat"]["dir"]}/{x["cat"]["compat"]["dir"]}/index.html#{capsules.body_anchor(x["body"])}'
    trs, heads, last = "", "", None
    for k, b in bodies.items():  # 頭文字ごとに分け、上の頭文字の目次から飛べるようにする
        c = "0" if k[:1].isdigit() else k[:1]
        if c != last:
            label = e("数字" if c == "0" else c)
            heads += f'<a href="#i-{ord(c):x}">{label}</a>'
            trs += ("</ul>" if last is not None else "") + f'<h3 id="i-{ord(c):x}">{label}</h3><ul class="mlst">'
            last = c
        trs += f'<li data-k="{e(k)}"><a href="../{b["url"]}">{e(b["name"])}</a></li>'
    trs += "</ul>"
    kinds = list(dict.fromkeys(x["cat"]["compat"].get("kind", x["cat"]["hub_name"]) for x in rows))
    lists = "".join(f'<li><a href="../{cg["dir"]}/{cg["compat"]["dir"]}/index.html">{e(cg["compat"]["h1"])}</a></li>'
                    for cg, _ in catalogs if cg.get("compat"))
    desc = f'お手元の本体の型番から、使えるメーカー純正の消耗品（{"・".join(kinds)}）と今日の最安値を探せます。'
    body = f"""<h1>本体の型番から消耗品を探す</h1>
<p>{e(desc)}本体の型番は、本体の側面・底面や取扱説明書で確かめてください。いまは{len(bodies)}型番を載せています。</p>
{models.finder_html("../", updated, rows[0]["body"], table=True)}
<h2>消耗品の種類から選ぶ</h2><ul class="guidelist">{lists}</ul>
<h2>型番の一覧</h2><p class="small">型番を押すと、使える純正の消耗品と今日の最安が出ます。</p><nav class="subtoc" id="toc" aria-label="型番の頭文字">{heads}</nav>
<div id="tb">{trs}</div>
<p class="muted small">※ 対応する本体は、各メーカーの公式の製品情報で確認したものだけを載せています。載っていない本体や、ご不明な点は、各メーカーにお問い合わせください。メーカー純正品だけを載せています（互換品は含みません）。</p>
<p class="muted small">※ 価格はYahoo!ショッピングの公開情報から自動で取得しています（商品ごとに順に取得。このページの更新：{e(updated)}）。当サイトは、商品を実際に購入・使用していません。</p>"""
    # 検索結果に出る説明は 120 字まで（種類の名前は全部を本文に出している）
    d0, d1 = "お手元の本体の型番から、使えるメーカー純正の消耗品（", f"{len(kinds)}種類）と今日の最安値を探せます。対応する本体はメーカー公式の情報で確認しています。"
    write("taiou/index.html", page(conf, "家電・プリンター・浄水器の型番から純正の消耗品を探す（対応表）", body, 1,
                                   d0 + _fit_names(kinds, DESC_MAX - len(d0 + d1), more=True) + d1, updated, [("本体の型番で探す", "taiou/")]))
    return len(rows)


def _amz_kw(conf, kw) -> str:
    """ランキングの行ごとの、Amazon の価格と比べる小さなボタン（検索語を指定）"""
    tag = conf["site"].get("amazon_tag")
    if not tag or not kw:
        return ""
    url = "https://www.amazon.co.jp/s?" + urllib.parse.urlencode({"k": kw, "tag": tag})
    return f'<a class="amzmini" href="{e(url)}" target="_blank" rel="sponsored noopener">Amazonの価格と比べる ›</a> ' + rakuten_link(conf, kw, "amzmini", "楽天市場の価格と比べる")


def _rank_amz(conf, kw) -> str:
    """ランキングの表ごとに 1 つの、Amazon・楽天市場の検索リンク（その表の種類で検索）。行ごとに置くと /ranking/ が
    1.6MB になっていたので表ごとにした（BACKLOG 0aim。各商品の Amazon・楽天リンクは商品ページ・比較ページにある）"""
    tag = conf["site"].get("amazon_tag")
    kw = " ".join((kw or "").replace("（", " ").replace("）", " ").split())  # 「NAS用 HDD（3.5インチ）」→「NAS用 HDD 3.5インチ」
    if not tag or not kw:
        return ""
    url = "https://www.amazon.co.jp/s?" + urllib.parse.urlencode({"k": kw, "tag": tag})
    return (f'<p class="small"><a class="amzmini" href="{e(url)}" target="_blank" rel="sponsored noopener">Amazonで「{e(kw)}」の価格と比べる ›</a> '
            + rakuten_link(conf, kw, "amzmini", f"楽天市場で「{kw}」の価格と比べる") + "</p>")


# ランキングのまとまりの検索語で、名前の最初の語では伝わらないもの（アンカー → 検索語）
_SUB_KW = {"g-pet-dental": "ペット 歯みがき", "g-pet-care": "ペット シャンプー", "g-home-laundry": "洗濯洗剤",
           "g-home-clean": "掃除用洗剤", "g-home-drain": "パイプ洗浄剤", "g-home-wc": "トイレ洗剤", "g-home-deodor": "消臭剤",
           "g-home-paper": "ティッシュ", "g-parts-kashitsu": "加湿器 フィルター"}


# まとまりのページの title・description での呼び方。サイトの中では上の分類（ペットなど）と並ぶのでわかるが、検索結果に
# 1 行だけ出ると何のページかわからない名前だけを書く（中分類-まとまり → 呼び方。見出し・パンくず・目次は config の名前のまま）。
# 中分類だけのキー（pet）は中分類ページの呼び方。「ペットの価格比較」だと動物の値段に見えるため
_SUB_TITLE = {"pet": "ペット用品・フード", "home-deo": "制汗剤・あせワキパット・ボディシート・日焼け止め",
              "pet-care": "ペット用シャンプー・お手入れ用品", "pet-dental": "犬・猫の歯みがき・お口のケア", "home-clean": "掃除用品",
              "pet-treat": "犬・猫のおやつ・ちゅ～る", "parts-shaver": "シェーバーの替刃・洗浄剤", "kogata": "小物家電", "parts": "家電の消耗品・交換部品",
              "home-drain": "パイプ洗浄剤・ぬめり取り・キッチン用洗剤", "parts-kashitsu": "加湿器・空気清浄機のフィルター・消耗品"}


def _sub_kw(xid: str, name: str) -> str:
    """ランキングのまとまりの検索語：_SUB_KW に無ければ、名前の括弧の中を除いた最初の語
    （「調味料（マヨネーズ・…）」→「調味料」、「野菜ジュース・果汁飲料・豆乳・甘酒」→「野菜ジュース」）"""
    if xid in _SUB_KW:
        return _SUB_KW[xid]
    return re.sub(r"（[^）]*）", "", name).split("・")[0].strip()


def _amz_mini(conf, cg, s) -> str:
    """比較ページの行ごとの、Amazon の価格と比べる小さなリンク（その商品の Amazon 検索）"""
    tag = conf["site"].get("amazon_tag")
    if not tag or not cg.get("amazon_keyword"):
        return ""
    kw = cg["amazon_keyword"].format(name=s["fl"].get("amazon_name", s["fl"]["name"]))
    url = "https://www.amazon.co.jp/s?" + urllib.parse.urlencode({"k": kw, "tag": tag})
    return f'<a class="amzmini" href="{e(url)}" target="_blank" rel="sponsored noopener">Amazonの価格と比べる ›</a> ' + _rakuten(conf, kw, "amzmini")


def _cross_units(conf, cats) -> None:
    """横断比較ページ（cross_pages）の単価の表示単位をそろえる（BACKLOG 0i）。ページに price_unit・price_per が無ければ、
    含まれるカタログの price_unit・price_per を使う（カタログ側と同じ単位に）。per_label は「〇〇あたり」の〇〇。
    単位を換算するページでは、config の文言の「1Lあたり」「1Lに換算」を表示の単位（例「100mLあたり」）に置き換える
    （label はカタログのページ・大分類のページ・サイト内検索でも使うので、ページを作る前にここで直す）"""
    byid = {c["id"]: c for c in cats}
    for x in conf.get("cross_pages", []):
        if x.get("_pl"):
            continue
        cg = next((byid[c] for c in x["catalogs"] if c in byid), {})
        x.setdefault("price_unit", cg.get("price_unit") or x["unit"])
        x.setdefault("price_per", cg.get("price_per", 1) if x["price_unit"] == cg.get("price_unit") else 1)
        pu = x["price_unit"]
        x["_pl"] = pu if pu[:1].isdigit() else f"1{pu}"
        if x["price_per"] != 1:
            for k in ("label", "title", "h1", "intro", "desc", "note", "pack_note"):
                if x.get(k):
                    x[k] = x[k].replace(f"1{x['unit']}あたり", f"{x['_pl']}あたり").replace(f"1{x['unit']}に換算", f"{x['_pl']}に換算")


def _unit_scale(cat_unit: str, page_unit: str) -> float:
    """横断比較で、カタログの量（L・kg）をページの単位（mL・g）にそろえる倍率。同じ単位なら 1。換算できない組み合わせはエラーにする"""
    if cat_unit == page_unit:
        return 1
    scale = {("L", "mL"): 1000, ("kg", "g"): 1000, ("mL", "L"): 0.001, ("g", "kg"): 0.001}.get((cat_unit, page_unit))
    if scale is None:
        raise ValueError(f"横断比較の単位を換算できません：{cat_unit} → {page_unit}")
    return scale


def _cross_rows(have, u, it) -> tuple[list, dict]:
    """横断比較の 1 つの見出し（config の items の 1 行）の商品を、1 個で買うときの単価の安い順に並べる。
    have は [(カタログ, 商品ごとのまとめ)]、u はページの単位。返り値は ([(カタログ, 商品)], {カタログ id: 単位をそろえる倍率})"""
    fid, _, *members = it
    if members:  # 明示した「カタログ/商品ID」の一覧（商品 ID がカタログごとに違うとき。例 /hamigaki/）
        want = set(members[0])
        rows = [(cg, s) for cg, summ in have for s in summ if f'{cg["id"]}/{s["fl"]["id"]}' in want]
    else:
        rows = [(cg, s) for cg, summ in have for s in summ if s["fl"]["id"] == fid]
    # カタログごとに単位が違うとき（L と mL など）は、ページの単位にそろえてから並べる
    k = {cg["id"]: _unit_scale(cg["unit"], u) for cg, _ in rows}
    rows.sort(key=lambda r: r[1]["box"]["per_cup"] / k[r[0]["id"]])
    return rows, k


def _form_list(head, unit_label, unit, rows, pre, series=False) -> str:
    """種類ごとのページの「安い順」（ブランド・シリーズごとにいちばん安い 1 つ）。rows は [(カタログ, 商品, 単価)]（並べ替え済み）。
    series は、商品名が「単3形」のようにどのシリーズでも同じとき、シリーズ名を大きく出す。
    2 つ以上のブランド・シリーズが並ばないときは比較にならないので出さない"""
    if len(rows) < 2:
        return ""
    out = ""
    for i, (cg, s, v) in enumerate(rows, 1):
        b = s["box"]
        big, sub = (cg["hub_name"], s["fl"]["name"]) if series else (s["fl"]["name"], cg["hub_name"])
        amount = _qty(b["cups"], cg["unit"])
        img = f'<img src="{e(s["img"])}" alt="" width="64" height="64" loading="lazy" decoding="async">' if s.get("img") else ""
        out += (f'<a href="{pre}{cg["dir"]}/{s["fl"]["id"]}/index.html"><span class="rk">{i}</span>{img}'
                f'<span class="t"><span class="n">{e(big)}</span><small class="sr">{e(sub)}</small>'
                f'<small>{e(amount)}分{f"（{b["boxes"]}{e(s["pk"])}まとめ）" if b["boxes"] > 1 else ""} {yen(b["price"])}・{"送料無料" if b["shipping"] == 2 else "送料別"}</small></span>'
                f'<span class="p">{_pc(v)}<small>円/{e(unit)}</small></span></a>')
    return (f'<p class="runh"><b>{e(head)}</b><span class="muted small">{e(unit_label)}あたりの安い順</span></p><div class="run fr">{out}</div>')


def _sub_tops(tops, pre) -> str:
    """まとまりのページの先頭の 1 行の結論。下の「安い順」の表（_form_list）ごとの 1 位を、表と同じ単価・単位で出す。
    表ごとに単位・数え方がそろっているので、表をまたいで 1 位は決めない。表が 4 つ以上あるページは長くなるので、
    先頭の表の 1 位だけを、先頭の表であることと、表をまたいで比べていないことを添えて出す"""
    from .capsules import SHIP
    if not tops:
        return ""
    out, n = "", len(tops)
    for head, pl, unit, (cg, s, v) in tops[:1] if n > 3 else tops:
        b = s["box"]
        amount = _qty(b["cups"], cg["unit"])
        row = {"href": f'{pre}{cg["dir"]}/{s["fl"]["id"]}/index.html', "name": s["fl"]["name"] if len(s["fl"]["name"]) > 8 else f'{cg["hub_name"]} {s["fl"]["name"]}', "per": _pc(v), "unit": unit,
               "total": f'{yen(b["price"])}（{amount}分{f"・{b["boxes"]}{s["pk"]}まとめ" if b["boxes"] > 1 else ""}）', "shop": b["shop"],
               "free": b["shipping"] == 2, "ship": SHIP.get(b["shipping"], SHIP[1])[0]}
        if n > 3:
            out += design.cheapest_line(row, f'{head}（下の{n}つの表の 1 つめ）のきょうの{pl}あたりの最安', design.when([b["last_seen"]]),
                                        f'表をまたいだ順位は付けていません。ほかの{n - 1}つの表の 1 位は下の表で。')
        else:
            out += design.cheapest_line(row, f'{head + "の" if n > 1 else ""}きょうの{pl}あたりの最安', design.when([b["last_seen"]]))
    return out


def _loose_n(s) -> int:
    """横断比較の行の商品が「1本ごとの JAN（本数は出品ごと。capsules の loose）」なら、box の出品の本数。そうでなければ 0。
    loose の商品は出品 1 件を 1 セットと数える（24本のケースでも boxes は 1）ので、「1本で買う」とは書けない"""
    skus = s["fl"].get("skus") or []
    if not skus or not all(k.get("loose") for k in skus):
        return 0
    return round(s["box"]["cups"] / skus[0]["units"])


def _cross_top(x, it, top, k, per) -> str:
    """横断比較の 1 つの表（見出し）の 1 位を、ページの先頭の 1 行にする（design.cheapest_line。型番で選ぶ消耗品の一覧と同じ見せ方）。
    表ごとに単位・数え方がそろっているので、表をまたいで 1 位は決めない（表が複数なら表ごとに 1 行）。
    値は表の 1 位の行の「1パックで買う最安」の列と同じ（1 個売りが無い商品はまとめ売りの値で、そう書く）"""
    from .capsules import SHIP
    cg, s = top
    o, f = s["box"], k[cg["id"]]
    u, pw = x["unit"], x.get("pack_word", "パック")
    name = s["fl"]["name"] if x.get("row_label") == "item" else cg["hub_name"]
    head = it[1] if len(x["items"]) > 1 else ""
    n = _loose_n(s)
    how = (f'{n}{cg.get("count_word", "本")}入りの出品' if n > 1 else f"1{pw}で買う場合") if n else (
        f'{o["boxes"]}{s["pk"]}のまとめ買い' if o["boxes"] > 1 else f"1{pw}で買う場合")
    row = {"href": f'../{cg["dir"]}/{s["fl"]["id"]}/index.html', "name": name, "per": per(o["per_cup"] / f * x.get("price_per", 1)),
           "unit": re.sub(r"^1(?=\D)", "", x.get("_pl") or f"1{u}"), "total": f'{yen(o["price"])}（{f"{n}{cg.get("count_word", "本")}・" if n else ""}{round(o["cups"] * f, 3):g}{u}分）',
           "shop": o["shop"], "free": o["shipping"] == 2, "ship": SHIP.get(o["shipping"], SHIP[1])[0],
           "tori": bool(TORI_RE.search(o.get("name") or ""))}
    return design.cheapest_line(row, f'{head + "の" if head else ""}きょうの最安（{how}）', design.when([o["last_seen"]]))


def _cross(conf, catalogs, write, updated) -> list[dict]:
    """カタログ横断の比較ページ（config の cross_pages。例 /denchi/：乾電池のサイズごとに、シリーズ別の1本あたり最安を並べる）

    行は各カタログの商品（items の ID が同じもの）のまとめ（build_pages の返り値）から作る。今日のデータがある
    カタログが 2 つ未満なら、そのページは作らない。返り値は作ったページの設定
    """
    caps = {cg["id"]: (cg, summ) for cg, summ in catalogs}
    made = []
    for x in conf.get("cross_pages", []):
        have = [caps[c] for c in x["catalogs"] if c in caps]
        if len(have) < 2:
            continue
        u = x["unit"]
        pw = e(x.get("pack_word", "パック"))
        pp = x.get("price_per", 1)  # 並び順は換算前の値のまま、表示だけ price_unit あたりに換算
        pl = e(x.get("_pl") or f"1{u}")

        def per(v):
            return f"{v:,.0f}" if v >= 100 else f"{v:.1f}"
        sections, n_rows, no_single, tops = "", 0, False, ""
        # 本数が出品ごとの商品（ケース・ばら売りを 1 出品として数える）だけのページ：列は「いちばん安い出品」の 1 つにし、本数を出す
        loose = all(_loose_n(s) for it in x["items"] for _, s in _cross_rows(have, u, it)[0])
        for it in x["items"]:
            fid, fname = it[:2]
            rows, k = _cross_rows(have, u, it)
            if not rows:
                continue
            n_rows += len(rows)
            tops += _cross_top(x, it, rows[0], k, per)
            trs = ""
            for i, (cg, s) in enumerate(rows, 1):
                box, bulk = ({**o, "per_cup": o["per_cup"] / k[cg["id"]], "cups": f'{round(o["cups"] * k[cg["id"]], 3):g}'} if o and k[cg["id"]] != 1 else o
                             for o in (s["box"], s["bulk"]))
                # 1 個売りの出品が無い商品は、box に何個かのまとめ売り（ケースなど）が入っている。「1個で買う」の列には出さない
                if box["boxes"] > 1:
                    box, bulk, no_single = None, bulk or box, True
                href = f'../{cg["dir"]}/{s["fl"]["id"]}/index.html'
                if x.get("row_label") == "item":  # 行の見出しを商品名に（シリーズ名は下に小さく）
                    head, sub = s["fl"]["name"], cg["hub_name"]
                    # 小見出しは商品のまとまり（例「キュレル コンディショナー」）を優先。カタログ名（例「シャンプー（キュレル）」）だと
                    # コンディショナーの行にも「シャンプー」と出るため。まとまりの名前にブランドが入っていないとき（香り名だけ等）はカタログ名のまま
                    glabel = next((g.get("label") for g in cg.get("groups", []) if g.get("id") == s["fl"].get("group")), None)
                    brand = re.search(r"（(.+?)）", cg["hub_name"])
                    if glabel and brand and brand.group(1) in glabel:
                        sub = glabel
                else:
                    head, sub = cg["hub_name"], fname
                img = s.get("img")
                pic = (f'<img src="{e(img)}" alt="" width="48" height="48" loading="lazy" decoding="async">' if img
                       else '<div class="noimg" style="width:48px;height:48px"></div>')
                # 狭い画面では 1 行を 1 枚のカードにする（table.list.hubt。値段の欄は data-l を見出しにして 2 つずつ並べる）
                trs += (f'<tr><td class="rank">{i}</td><td class="thumb">{pic}</td><td class="nm"><a href="{href}"><b>{e(head)}</b></a>'
                        f'<div class="muted small">{e(sub)}</div>{_amz_mini(conf, cg, s)}</td>'
                        + (f'<td class="num" data-l="いちばん安い出品（{pl}あたり）"><b>{per(box["per_cup"] * pp)}円</b><div class="muted small">{_loose_n(s)}{e(cg.get("count_word", "本"))}（{float(box["cups"]):g}{e(u)}分） {yen(box["price"])}</div></td>'
                           f'<td class="num" data-l="出品数">{s["n"]}</td></tr>' if loose else
                        (f'<td class="num" data-l="1{pw}で買う最安（{pl}あたり）"><b>{per(box["per_cup"] * pp)}円</b><div class="muted small">{box["cups"]}{e(u)}分 {yen(box["price"])}</div></td>' if box else f'<td class="num" data-l="1{pw}で買う最安（{pl}あたり）">―</td>')
                        + f'<td class="num" data-l="まとめ買いの最安（{pl}あたり）">' + (f'{per(bulk["per_cup"] * pp)}円<div class="muted small">{bulk["cups"]}{e(u)}分 {yen(bulk["price"])}</div>' if bulk else "―")
                        + f'</td><td class="num" data-l="出品数">{s["n"]}</td></tr>'))
            cols = (f'<th>いちばん安い出品<br>（{pl}あたり）</th>' if loose else
                    f'<th>1{pw}で買う最安<br>（{pl}あたり）</th><th>まとめ買いの最安<br>（{pl}あたり）</th>')
            sections += (f'<h2 id="{e(fid)}">{e(fname)}</h2><div class="tablewrap"><table class="list hubt"><thead><tr><th class="rank">順位</th><th></th><th>{"商品" if x.get("row_label") == "item" else "シリーズ"}</th>'
                         f'{cols}<th>出品数</th></tr></thead>'
                         f'<tbody>{trs}</tbody></table></div>')
        if not n_rows:
            continue
        toc = "".join(f'<a href="#{e(it[0])}">{e(it[1])}</a>' for it in x["items"] if f'id="{it[0]}"' in sections)
        lists = "".join(f'<li><a class="tap" href="../{cg["dir"]}/index.html">{e(cg["hub_name"])}</a></li>' for cg, _ in have)
        # 結論（表ごとの 1 位）を説明文より先に出す。375px では説明文（120〜330 字）が先だと、結論が最初の画面に入らなかった。
        # LEAD は、選び方ガイドのリンク（_with_guides）を結論と説明文のあいだに入れる目印（種類ごとのページと同じ）
        body = f"""{design.tag(design.genre(x), "../")}<h1>{e(x["h1"])}</h1>
{tops}{design.LEAD if tops else ""}<p>{x["intro"]}</p>
<nav class="subtoc" aria-label="このページの見出し">{toc}</nav>
{sections}
<div class="summary"><b>見かた</b><ul>
{f"<li>「いちばん安い出品」は、その商品の出品（24本のケースや12本のセットなど、本数は出品ごと）のうち、{pl}あたりがいちばん安いものです。下の小さな字は、その出品の本数・合計の容量・値段です。</li>" if loose else
 f"""<li>「1{pw}で買う最安」は、{x.get("pack_note") or f"そのシリーズで1{pw}だけ買うときに、{pl}あたりがいちばん安い出品です（本数の多いパックほど安くなりがちです）"}。</li>
<li>「まとめ買いの最安」は、同じ{pw}を何{pw}かまとめて売る出品のほうが安いときだけ出しています。{f"1{pw}だけの出品が今日は見つからない商品は、左の列を「―」にして、まとめ売りの最安だけを出しています。" if no_single else ""}</li>"""}
<li>{x.get("note") or f"{pl}あたりは、本数で割った価格です。送料・ポイントは含みません。電池の性能や持ちの比較ではありません。"}</li></ul></div>
<h2>シリーズごとのページ</h2><ul class="guidelist">{lists}</ul>
<p class="muted small">※ 価格はYahoo!ショッピングの公開情報から自動で取得しています（商品ごとに順に取得。このページの更新：{e(updated)}）。品番と本数は各メーカーの製品ページで確認しています。当サイトは、商品を実際に購入・使用していません。</p>"""
        write(f'{x["id"]}/index.html', page(conf, x["title"], body, 1, x["desc"], updated, [*group_trail(conf, x), (x["label"], f'{x["id"]}/')]))
        made.append(x)
    return made


def _search(conf, glist, enriched, catalogs, guides, uses, write, updated, cross=(), bundle=(), subs=(), recalls=()) -> int:
    """サイト内検索（/search/）。全ページの見出し・型番・味の名前・JAN を search/data.json に書き、ブラウザ側の JS で探す

    data.json の 1 件：t 見出し・u ルートからのパス・c 種類・s 補足・p 価格の表示・x 検索だけに使う語・o 並び順（小さいほど上）
    """
    from . import capsules, models, netsuper
    cats = {c["id"]: c for c in conf["categories"]}
    out = []

    def add(t, u, c, s="", p="", x="", o=5):
        out.append({k: v for k, v in {"t": t, "u": u, "c": c, "s": s, "p": p, "x": x, "o": o}.items() if v != ""})

    def per(v):
        return f"{v:,.0f}" if v >= 100 else f"{v:.1f}"

    for g in glist:
        add(g["name"], f'{g["id"]}/', "分類", g.get("desc", ""), x=g.get("nav", ""), o=0)
        for s in g.get("sections", []):
            add(s["name"], f'{g["id"]}/{s["id"]}/', "分類", g["name"], o=0)
    for c in conf["categories"]:
        add(f'{c["name"]} 価格比較', f'{c["id"]}/', "カテゴリ", f'{c["unit_label"]}で比較', o=0)
    for cg, summ in catalogs:
        d, u = cg["dir"], cg["unit"]
        add(cg.get("card_title") or cg["hub_name"], f"{d}/", "カテゴリ", f'{cg["per_label"]}あたりで比較',
            x=f'{cg["hub_name"]} {cg.get("nav_label", "")} {cg.get("about_label", "")}', o=0)
        glabel = {gr["id"]: gr["label"] for gr in cg.get("groups", [])}
        for sm in sorted(summ, key=lambda s: s["box"]["per_cup"]):
            fl = sm["fl"]
            add(f'{cg["hub_name"]} {fl["name"]}', f'{d}/{fl["id"]}/', cg["hub_name"], glabel.get(fl.get("group"), ""),
                f'1{sm["pk"]}で買う最安 {per(sm["box"]["per_unit"])}円/{cg["price_unit"]}',
                " ".join([cg.get("about_label", "")] + [s["jan"] for s in fl["skus"]]), o=1)
        if cg.get("compat"):
            cp = cg["compat"]
            add(cp["h1"], f'{d}/{cp["dir"]}/', "対応表", cg["hub_name"], o=1)
            for x in capsules.compat_index(cg, summ):
                add(f'{x["body"]}（本体）', models.model_path(x["body"]) if models.has_page(x) else f'{d}/{cp["dir"]}/#{capsules.body_anchor(x["body"])}',
                    "型番", f'{x["series"]}{"・" + x["status"] if x["status"] else ""}　使える{cp.get("kind", cg["hub_name"])}：'
                    + "、".join(fl["name"] for fl, _ in x["items"]), o=2)
    for name, path, sec, words in subs:  # 種類ごとのページ（/daily/food/coffee/ など）
        add(name, path, "分類", sec, x=words, o=0)
    for xp in cross:
        add(xp["label"], f'{xp["id"]}/', "比較", xp["desc"], x=xp["title"], o=0)
    if bundle:
        add(netsuper.LABEL, netsuper.PATH, "比較", "店ごとの最安の単価と、サイト全体の最安の単価を比較", x=" ".join(["ネットスーパー", *bundle]), o=0)
    for gd in guides:
        add(gd["title"], f'guide/{gd["slug"]}/', "選び方ガイド", gd["desc"], o=1)
    for us in uses:
        add(us["title"], f'use/{us["id"]}/', "用途別", f'{cats[us["category"]]["name"]}・{us["n"]}商品', o=1)
    for x in sorted(enriched, key=lambda x: (x["cat"]["id"], x["up"] or 0)):
        it, cat = x["it"], x["cat"]
        add(shorten_name(it["name"], 70), f'item/{slug(it["item_code"])}/', kind_name(cat, it["name"]) or cat["name"],
            capacity_label(it["capacity_gb"], it["mah"], cat["metric"]), yen(it["last_price"]), it["name"], o=3)
    for x in recalls:  # リコール情報（/recall/ と、1 件ごとの行。recall.build が作る）
        add(x["t"], x["u"], x["c"], x.get("s", ""), x=x.get("x", ""), o=x.get("o", 5))
    write("search/data.json", json.dumps(out, ensure_ascii=False, separators=(",", ":")))

    desc = "商品名・味の名前・本体の型番・JAN コードで、プライスログの全ページから探せます。"
    body = f"""<h1>サイト内検索</h1>
<p>{e(desc)}複数の語を空白で区切ると、すべてを含むものを探します（例：「ちゅ～る まぐろ」「SSD 2TB」「MD301」）。</p>
<form id="sf" class="sbox" action="./" method="get" role="search" hidden><input id="sq" name="q" type="search" placeholder="例：まぐろ、ラテマキアート、MD301、1TB" autocomplete="off" aria-label="検索する語"> <button type="submit">検索</button></form>
<p id="sn" class="muted small"></p>
<ul id="sr" class="guidelist"></ul>
<noscript><p>検索には JavaScript を使います。次の分類のページからたどってください。</p></noscript>
<h2>分類から探す</h2><ul class="guidelist">{"".join(f'<li><a href="../{g["id"]}/index.html">{e(g["name"])}</a></li>' for g in glist)}<li><a href="../taiou/index.html">本体の型番から消耗品を探す</a></li><li><a href="../guide/index.html">選び方ガイド</a></li></ul>
<p class="muted small">※ 価格は商品ごとの取得時点のものです（このページの更新：{e(updated)}）。当サイトは、商品を実際に購入・使用していません。</p>
<script>(function(){{var f=document.getElementById("sf"),q=document.getElementById("sq"),n=document.getElementById("sn"),r=document.getElementById("sr"),D=null;f.hidden=false;
function k(s){{s=(s||"");s=s.normalize?s.normalize("NFKC"):s;s=s.toUpperCase().replace(/[\\u30a1-\\u30f6]/g,function(c){{return String.fromCharCode(c.charCodeAt(0)-96)}});return s.replace(/[\\s\\-‐－ー～〜~・()（）「」]/g,"")}}
function h(s){{return String(s).replace(/[&<>"]/g,function(c){{return{{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}}[c]}})}}
function go(){{var v=q.value.trim();if(history.replaceState)history.replaceState(null,"",v?"?q="+encodeURIComponent(v):"./");r.innerHTML="";if(!v){{n.textContent="";return}}if(!D){{n.textContent="読み込み中…";return}}
var ws=v.split(/[\\s　]+/).map(k).filter(Boolean),hit=[];D.forEach(function(d){{if(ws.every(function(w){{return d.K.indexOf(w)>=0}}))hit.push([ws.every(function(w){{return d.T.indexOf(w)>=0}})?0:1,(d.o==null?5:d.o),d])}});
hit.sort(function(a,b){{return a[0]-b[0]||a[1]-b[1]}});n.textContent=hit.length?hit.length+"件"+(hit.length>60?"（上位60件を表示）":""):"見つかりませんでした。語を短くするか、別の言い方（例：「マグロ」→「まぐろ」、型番の一部）でお試しください。";
r.innerHTML=hit.slice(0,60).map(function(x){{var d=x[2];return'<li><span class="badge">'+h(d.c)+'</span> <a href="../'+h(d.u)+'"><b>'+h(d.t)+'</b></a>'+(d.p?' <span class="price small">'+h(d.p)+'</span>':'')+(d.s?'<br><span class="muted small">'+h(d.s)+'</span>':'')+'</li>'}}).join("")}}
q.addEventListener("input",go);f.addEventListener("submit",function(ev){{ev.preventDefault();go()}});
var m=/[?&]q=([^&]*)/.exec(location.search);if(m){{try{{q.value=decodeURIComponent(m[1].replace(/\\+/g," "))}}catch(_){{}}}}
fetch("data.json?v={e(updated[:16]).replace(" ", "T")}").then(function(x){{return x.json()}}).then(function(a){{a.forEach(function(d){{d.T=k(d.t);d.K=k(d.t+" "+(d.c||"")+" "+(d.s||"")+" "+(d.x||""))}});D=a;go()}}).catch(function(){{n.textContent="検索データを読み込めませんでした。時間をおいてお試しください。"}});}})();</script>"""
    meta = ("商品名・味の名前・本体の型番・JANコードで、商品ごとの最安値のページ、使える消耗品の対応表、選び方ガイド"
            f"{'、リコール情報' if recalls else ''}をまとめて探せます。空白で区切ると、すべての語を含むものに絞れます。")
    write("search/index.html", page(conf, "サイト内検索｜商品名・型番・JANコードで最安値を探す", body, 1, meta, updated, [("サイト内検索", "search/")]))
    return len(out)


def _rank_groups(g, blocks) -> list[tuple]:
    """ランキングの表を、大分類の中の中分類（食品・飲料／ペット など）と、その中のまとまり（コーヒー など）に分ける。
    返り値は [(アンカー, 名前, [(アンカー, 名前, [表])])]。中分類の無い大分類は 1 つのまとまりにする"""
    if not blocks:
        return []
    secs = g.get("sections") or []
    if not secs:
        return [(f'g-{g["id"]}', g["name"], [(f'g-{g["id"]}-all', g["name"], blocks)])]
    out = []
    for s in secs:
        items, subs, used = [b for b in blocks if b[0].get("section") == s["id"]], [], set()
        for sub in s.get("subs", []):
            got = sorted([b for b in items if b[0]["id"] in sub["ids"]], key=lambda b: sub["ids"].index(b[0]["id"]))
            used |= {b[0]["id"] for b in got}
            if got:
                subs.append((f'g-{s["id"]}-{sub["id"]}', sub["name"], got))
        rest = [b for b in items if b[0]["id"] not in used]
        if rest:
            subs.append((f'g-{s["id"]}-other', "その他", rest))
        if subs:
            out.append((f'g-{s["id"]}', g["name"] if len(secs) == 1 else s["name"], subs))
    return out


def _drop_name(d, paged) -> str:
    nm = e(shorten_name(d["name"], 60))
    return f'<a href="../item/{slug(d["item_code"])}/index.html">{nm}</a>' if d["item_code"] in paged else nm


def _ranking(conf, glist, cats, enriched, catalogs, deal_rows, today: str, write, updated) -> bool:
    """ランキングページ（/ranking/）：今週の値下げ額の大きい順（値下がり検知と同じ基準の検知だけ）と、
    カテゴリの容量ごとの単価1位・カタログの1単位あたりが安い順。データから毎回作る"""
    heads = _guide_heads()
    since7 = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=6)).strftime("%Y-%m-%d")
    seen: dict = {}
    for d in deal_rows:
        if d["date"] >= since7 and d["ref_price"] and d["ref_price"] > d["price"]:
            k = same_item_key(d)  # 店違いの同じ商品は、いちばん安い 1 件だけ（同じなら値下げ額の大きいほう）
            o = seen.get(k)
            if not o or (d["price"], d["price"] - d["ref_price"]) < (o["price"], o["price"] - o["ref_price"]):
                seen[k] = d
    drops = sorted(seen.values(), key=lambda d: d["ref_price"] - d["price"], reverse=True)[:20]
    paged = {x["it"]["item_code"] for x in enriched}  # 商品ページがある出品だけリンクする（値下げを検知したあと出品が消えたものはページが無い）
    drop_html = "".join(
        f'<tr><td class="rank r{min(i, 4)}">{i}</td><td class="thumb">{thumb(d, 1, 48)}</td><td class="nm">{_drop_name(d, paged)}'
        f'<div class="muted small">{e(_cat_label(cats, d))} {e(capacity_label(d["capacity_gb"], d["mah"], cats.get(d["category"], {}).get("metric", "")))}・{e(d["date"])}</div>{_amz_kw(conf, amazon_kw(d["name"]))}</td>'
        f'<td class="num" data-l="値下げ額"><b class="down">-{yen(d["ref_price"] - d["price"])}</b><div class="muted small">-{d["drop_pct"]}%</div></td>'
        f'<td class="num" data-l="検知時の価格">{yen(d["price"])}<div class="muted small">中央値 {yen(d["ref_price"])}</div></td></tr>' for i, d in enumerate(drops, 1))
    sections = ""
    caps_by_id = {cg["id"]: caps for cg, caps in catalogs}
    toc = [("drops", "今週の値下げ額ランキング", [])]
    for g in glist:
        blocks = []  # (カテゴリかカタログ, アンカー, 短い名前, 中身, Amazon・楽天の検索語か None)
        for cat, kd in [(c, k) for c in g["cats"] for k in (c.get("kinds") or [None])]:
            xs = [x for x in enriched if x["cat"]["id"] == cat["id"] and x["up"] and (kd is None or x["kind"] == kd["id"])]
            if not xs:
                continue
            cname, cdir = (kd["name"], f'{cat["id"]}/{kd["id"]}') if kd else (cat["name"], cat["id"])
            cap = cat["metric"] == "capacity"
            keyf = (lambda x: x["it"]["capacity_gb"]) if cap else (lambda x, cat=cat: _bucket(cat, x["it"]))
            top: dict = {}
            cnt: dict = {}
            for x in xs:
                k = keyf(x)
                cnt[k] = cnt.get(k, 0) + 1
                if k not in top or x["up"] < top[k]["up"]:
                    top[k] = x
            top = {k: x for k, x in top.items() if cnt[k] >= 3}  # 出品が少ない区分は、誤った単価が1位になりやすいので出さない
            if not top:
                continue
            kl = _dim(cat)
            rows = "".join(
                f'<tr><td class="num" data-l="{kl}">{e(str(capacity_label(k, None) if cap else k))}</td>'
                f'<td class="thumb">{thumb(x["it"], 1, 48)}</td><td class="nm"><a href="../item/{slug(x["it"]["item_code"])}/index.html">{e(shorten_name(x["it"]["name"], 60))}</a>'
                f'<div class="muted small">{shop_html(x["it"]["shop"])}{"" if x["it"]["postage_included"] else " ・送料別"} {_tori(x["it"]["name"])}</div></td>'
                f'<td class="num" data-l="価格">{yen(x["it"]["last_price"])}</td><td class="num" data-l="{e(cat["unit_label"])}"><b>{unit_fmt(x["up"])}</b></td></tr>'
                for k, x in sorted(top.items(), key=lambda kv: (kv[0] is None, kv[0] if cap else (kv[1]["it"]["mah"] or kv[1]["it"]["capacity_gb"] or 9e9))))
            rid = "r-" + cdir.replace("/", "-")
            blocks.append((cat, rid, cname, f'<HH id="{rid}">{e(cname)}（{kl}ごとの1位）</HH>{_guide_bar([h for h in heads if h["main"] and h["cat"] == cat["id"]], "../")}'
                     f'<div class="tablewrap"><table class="list hubt"><thead><tr><th>{kl}</th><th></th><th>商品</th><th>価格</th>'
                     f'<th>{e(cat["unit_label"])}</th></tr></thead><tbody>{rows}</tbody></table></div>'
                     f'<p class="kall"><a href="../{cdir}/index.html">{e(cname)}のランキングをすべて見る ›</a></p>', cname))
        for cg in g["catalogs"]:
            caps = caps_by_id.get(cg["id"])
            if not caps or cg.get("alcohol"):  # お酒はランキングに出さない（注意書きのあるお酒のページだけで見せる）
                continue
            u, pl = cg["unit"], cg["per_label"]
            # 上位 3 つまで。Google が読むのは HTML の先頭 2MB までで、10 個ずつ出すと 2.8MB になっていた（BACKLOG 0seo。全部の順位は各カタログのページにある）
            xs = sorted(caps, key=lambda s: s["best"]["per_cup"])[:3]
            rows = "".join(
                f'<tr><td class="rank r{min(i, 4)}">{i}</td><td class="thumb">{_pic(s.get("img"), 48)}</td><td class="nm"><a href="../{cg["dir"]}/{s["fl"]["id"]}/index.html">{e(s["fl"]["name"])}</a></td>'
                f'<td class="num" data-l="最安の買い方（{pl}あたり）"><b>{_pc(s["best"]["per_unit"])}円</b><div class="muted small">{s["best"]["boxes"]}{e(s["pk"])}・{s["best"]["cups"]}{u}分 {yen(s["best"]["price"])}</div></td>'
                f'<td class="num" data-l="1つで買う場合（{pl}あたり）">{_pc(s["box"]["per_unit"])}円</td></tr>' for i, s in enumerate(xs, 1))
            rid = f'r-{cg["id"]}'
            blocks.append((cg, rid, cg["hub_name"], f'<HH id="{rid}">{e(cg["hub_name"])}（{pl}あたりが安い順）</HH>'
                     f'<div class="tablewrap"><table class="list hubt"><thead><tr><th class="rank">順位</th><th></th><th>商品</th><th>最安の買い方<br>（{pl}あたり）</th>'
                     f'<th>1つで買う場合<br>（{pl}あたり）</th></tr></thead><tbody>{rows}</tbody></table></div>'
                     f'<p class="kall"><a href="../{cg["dir"]}/index.html">{e(cg["hub_name"])}の比較をすべて見る ›</a></p>',
                     (cg.get("amazon_hub_keyword") or cg["hub_name"]) if cg.get("amazon_keyword") else None))
        for sid, sname, subs in _rank_groups(g, blocks):
            # 中のまとまりが 1 つだけなら、まとまりの見出しは出さず、目次から直接それぞれの表へ飛ばす
            one = len(subs) == 1
            toc.append((sid, sname, [(b[1], b[2]) for b in subs[0][2]] if one else [(x[0], x[1]) for x in subs]))
            sections += f'<h2 id="{sid}">{e(sname)}</h2>'
            for xid, xname, bs in subs:
                # Amazon・楽天の検索リンクは、config のまとまり（コーヒー など）に表が 2 つ以上あれば、まとまりごとに 1 組
                # （表ごとだと /ranking/ が 0.98MB のうち 0.32MB がこのリンクだった。BACKLOG 0aim）。それ以外は表ごと
                per_sub = len(bs) > 1 and not xid.endswith(("-all", "-other")) and any(b[4] for b in bs)
                if not one:
                    sections += (f'<h3 id="{xid}" class="subh">{e(xname)}</h3>'
                                 + ('<p class="subtoc">' + "".join(f'<a href="#{b[1]}">{e(b[2])}</a>' for b in bs) + '</p>' if len(bs) > 1 else ""))
                if per_sub:
                    sections += _rank_amz(conf, _sub_kw(xid, xname))
                sections += "".join(b[3].replace("<HH", "<h3" if one else "<h4").replace("</HH>", "</h3>" if one else "</h4>")
                                    + ("" if per_sub or not b[4] else _rank_amz(conf, b[4])) for b in bs)
    if not sections:
        return False
    body = (f'<h1>ランキング（今週の値下げ額・単位あたりの安さ）</h1>'
            f'<p>毎日の価格データから自動で作っています。「今週の値下げ額」は、値下がり検知（30日最安値・急な値下がり）で見つかった出品を、'
            f'普段の価格（中央値）からの値下げ額が大きい順に並べたものです。そのあとは、1GB・1杯・1本・100mLあたりなどが安い順です。</p>'
            f'{fold_toc(toc)}<h2 id="drops">今週の値下げ額ランキング</h2>'
            + (f'<div class="tablewrap"><table class="list hubt"><thead><tr><th class="rank">順位</th><th></th><th>商品</th><th>値下げ額</th><th>検知時の価格</th></tr></thead>'
               f'<tbody>{drop_html}</tbody></table></div>' if drops else '<p class="muted">この7日間の値下がり検知はありません。</p>')
            + sections
            + f'<p class="muted small">※ 価格はYahoo!ショッピングの公開情報から自動で取得したものです（商品ごとに順に取得。このページの更新：{e(updated)}）。送料・ポイントは含みません。'
              f'Amazonの価格は記録・比較していません。</p>')
    # 表の中の小さな補足（約 1,000 個）は class を「ms」（.muted.small と同じ見た目）に縮める（/ranking/ を軽くする。BACKLOG 0aim）
    body = body.replace('<div class="muted small">', '<div class="ms">')
    # 各マスの data-l（約 2,800 個・120KB）は、列ごとに同じなら見出しの組ごとの class にして <style> に 1 回だけ書く（見た目は同じ。/ranking/ を軽くする。BACKLOG 0seo）
    body = _hoist_labels(body)
    write("ranking/index.html", page(conf, "ランキング（今週の値下げ額・1GB・1杯・1本あたりが安い順）", body, 1,
                                     "今週の値下げ額が大きい商品と、SSD・HDDの1GBあたり、コーヒーカプセルの1杯あたり、ちゅ～るの1本あたりなどが安い商品のランキング。毎日自動更新。",
                                     updated, [("ランキング", "ranking/")]))
    return True


def _hoist_labels(html: str) -> str:
    """table.list.hubt の各マスの data-l（狭い画面のカードの見出し）が、列ごとにどの行でも同じなら、
    マスからは外し、見出しの組ごとに 1 つの class（L0・L1…）にして、ページ先頭の <style> に --l1〜--l8 として 1 回だけ書く
    （design.py の CSS が列の位置でそれを使う）。
    同じでない列や、num でないマスに data-l がある表、引用符を含む見出しの表はそのまま（/ranking/ と、カタログの一覧（capsules.build_pages）を軽くする。BACKLOG 0seo）"""
    def one(m):
        t = m.group(0)
        labels = {}
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S):
            if "<th" in row:
                continue
            for n, td in enumerate(re.findall(r"<td[^>]*>", row), 1):
                dl = re.search(r' data-l="([^"]*)"', td)
                num = re.search(r'class="[^"]*\bnum\b', td)
                if bool(dl) != bool(num) or n > 8:
                    return t
                if dl and labels.setdefault(n, dl.group(1)) != dl.group(1):
                    return t
        if not labels or any(c in v for v in labels.values() for c in "'\\&<>"):
            return t
        cls = sets.setdefault(";".join(f"--l{n}:'{v}'" for n, v in sorted(labels.items())), f"L{len(sets)}")
        return re.sub(r' data-l="[^"]*"', "", t).replace('<table class="list hubt">', f'<table class="list hubt {cls}">', 1)
    sets: dict[str, str] = {}
    out = re.sub(r'<table class="list hubt">.*?</table>', one, html, flags=re.S)
    return ("<style>" + "".join(f".{c}{{{v}}}" for v, c in sets.items()) + "</style>" if sets else "") + out


def _cat_label(cats, d) -> str:
    """値下がりの行のカテゴリ名。SSD・HDD は種類の名前（例：内蔵 M.2 SSD）にする"""
    cat = cats.get(d["category"])
    if not cat:
        return ""
    return kind_name(cat, d["name"]) or cat["name"]


def _deal_list(rows, cats, depth, paged: set | None = None) -> str:
    """paged：ページのある商品。入っていない商品（今は追跡していない）はリンクにせず名前だけ出す（リンク切れになるため）"""
    r = "../" * depth
    out = ""
    for d in rows:
        nm = e(shorten_name(d["name"], 70))
        cat = cats.get(d["category"], {"name": "", "unit_label": "", "metric": ""})
        kind = "30日最安値" if d["kind"] == "new_low" else "急な値下がり"
        out += (f'<div class="deal"><span class="badge good">{kind}</span> '
                f'<span class="muted small">{e(d["ts"][:16].replace("T", " "))} ・ {e(_cat_label(cats, d))} '
                f'{e(capacity_label(d["capacity_gb"], d["mah"], cat["metric"]))}</span><br>'
                + (f'<a href="{r}item/{slug(d["item_code"])}/index.html">{nm}</a>' if paged is None or d["item_code"] in paged else nm)
                + '<br>'
                f'<b class="price">{yen(d["price"])}</b> <span class="muted">中央値 {yen(d["ref_price"])} から '
                f'<b class="down">-{d["drop_pct"]}%</b></span></div>')
    return out or '<p class="muted">まだ検知はありません。</p>'


_SITE: dict = {}  # build() が config の site を入れる（_write で canonical と SNS 用の情報を付けるため）


def _head_meta(rel: str, text: str) -> str:
    """正規の URL（canonical）と、リンクを貼ったときに出るタイトル・説明・画像（OGP）を <title>・description から作って付ける"""
    base = _SITE.get("base_url", "").rstrip("/")
    mt, md = re.search(r"<title>(.*?)</title>", text, re.S), re.search(r'<meta name="description" content="([^"]*)">', text)
    if not (base and mt and md) or rel == "404.html":
        return text
    url = f'{base}/{re.sub(r"index[.]html$", "", rel)}'
    name = html.escape(_SITE.get("name", ""))
    title = re.sub(rf" [|] {re.escape(name)}$", "", mt.group(1))
    meta = (f'<link rel="canonical" href="{html.escape(url)}"><meta property="og:type" content="{"article" if re.match(r"guide/.+/", rel) else "website"}">'
            f'<meta property="og:site_name" content="{name}"><meta property="og:title" content="{title}"><meta property="og:description" content="{md.group(1)}">'
            f'<meta property="og:url" content="{html.escape(url)}"><meta property="og:image" content="{base}/og.png"><meta property="og:locale" content="ja_JP">'
            f'<meta name="twitter:card" content="summary_large_image">')
    return text[:md.end()] + meta + text[md.end():]


# 読み込むデータ（menu.json・models.json）の URL の版（?v=）は、データの中身の短いハッシュ。生成時刻にすると、中身が同じでも毎回全ページが変わる。
# 中身はそのデータを書くまで決まらないので、それより前のページには同じ長さの仮の文字を書いておき、生成の最後（_patch_late）に差し替える
MENU_V = "zzMENUVzzz"  # 「種類からさがす」の menu.json
_LATE: dict = {}  # 仮の文字 → 中身のハッシュ（まだ決まっていなければ None）。build() が入れる
_PENDING: list = []  # 仮の文字のまま書いたファイル：(パス, [(バイト位置, 仮の文字)])


def content_ver(text: str) -> str:
    """データの中身から作る版（仮の文字と同じ 10 文字）"""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:len(MENU_V)]


def set_late(token: str, text: str) -> None:
    """仮の文字 token の版を、データの中身 text から決める（これより後に書くページは、書くときに差し替える）"""
    _LATE[token] = content_ver(text)


def _patch_late() -> None:
    """仮の文字のまま書いたファイルの、その場所だけを版に書き換える（データが書かれなかった仮の文字は、空の中身の版にする）"""
    for t in {t for _, offs in _PENDING for _, t in offs if not _LATE.get(t)}:
        print(f"注意: {t} のデータが書かれていないので、版を仮の値にします")
        _LATE[t] = content_ver("")
    for p, offs in _PENDING:
        with open(p, "r+b") as f:
            for o, t in offs:
                f.seek(o)
                f.write(_LATE[t].encode("ascii"))
    _PENDING.clear()


_DIRS: set = set()  # 作ったフォルダ（ページごとに mkdir しない。build() が空にする）


def _policy_pages(conf, write, updated, catalogs, n_jan):
    """運営方針（/policy/）と免責事項（/disclaimer/）。はまスタナビの2ページにならう（ユーザーの決定 2026-12-26）。
    免責事項は、もと運営者情報の中にあった文を落とさずに独立させたもの。"""
    s = conf["site"]
    name = e(s.get("name", s["title"]))
    ask = ('<a href="../contact/index.html">お問い合わせフォーム</a>から' if s.get("contact_endpoint")
           else (s.get("contact_html", "") + "から" if s.get("contact_html") else ""))
    progs = "・".join(["バリューコマース"] + (["Amazonアソシエイト・プログラム"] if s.get("amazon_tag") else [])
                     + (["もしもアフィリエイト"] if s.get("moshimo_rakuten_id") else []))
    rc = _SITE.get("recall_on")
    policy = f"""<h1>運営方針（情報の集め方と掲載の決まり）</h1>
<p>{name}は、日用品・消耗品・ガジェットを「どう買うと安いか」を、単位あたりの価格で比べるサイトです。個人が運営しています。</p>
<h2>情報の出どころ</h2><ul>
<li><b>価格・在庫・送料</b>：Yahoo!ショッピングの公開 API から自動で取得しています。Amazon の価格は規約に沿って記録・比較せず、Amazon・楽天市場へのボタンは商品名で探す検索リンクです。</li>
<li><b>入り数・容量・対応機種</b>：JAN コードで決めた商品（{len(catalogs)} シリーズ・{n_jan:,} 品番）は、メーカー公式の製品情報で確かめた値を使っています。公式の一覧に無いものは、多くの販売ページで一致する表記で確かめています。</li>
{"<li><b>リコール情報</b>：消費者庁リコール情報サイトの公表内容をもとに、プライスログが整理しています。後継の機種は、メーカーが公式に名前を出しているものだけ「後継機種」と書いています。</li>" if rc else ""}
<li><b>選び方ガイド</b>：メーカー公式の情報と、当サイトが集めた価格の記録をもとに書いています。出典は各記事に載せています。</li></ul>
<p>取得の間隔・送料の扱い・セット品の読み方・比較から外す出品は、<a href="../about/data/index.html">価格の取り方とデータの決まり</a>に詳しく書いています。</p>
<h2>更新のしかた</h2>
<p>取得とページの作り直しは自動で 1 時間に 1 回ほど動きます（混雑で抜けることがあります）。JAN コードで決めた商品は、1 回に一部の品番だけを取得が古い順に問い合わせ、同じ品番は {conf.get("catalog_fetch", {}).get("min_interval_hours", 4)} 時間おきを目安に取り直します。品番ごとに取得した時刻が違うため、各ページに取得時点を書いています。</p>
<h2>掲載の決まり</h2><ul>
<li>商品を実際に買って使ったレビューではありません。使った感想・効き目・健康への効果は書きません。</li>
<li>並び順と「30日最安値」「普段より安い」などの判定は、記録した価格の数字だけで決めています。判定のしかたは<a href="../about/index.html">このサイトについて</a>にあります。</li>
<li>「おすすめ」「人気」のような、数字の裏づけのない言い方はしません。</li></ul>
<h2>誤りを見つけたら</h2>
<p>入り数・価格・対応機種などの誤りにお気づきの場合は、{ask}どの商品ページかを添えてお知らせください。確かめたうえで、速やかに直します。</p>
<h2>広告・アフィリエイトについて</h2>
<p>運営費をまかなうため、{progs}等のアフィリエイトプログラムを利用しています。リンク経由で商品が購入されると、当サイトに紹介料が支払われることがあります。掲載順位や判定は広告料によって変わらず、広告主の依頼で内容を変えることもありません。</p>"""
    write("policy/index.html", page(conf, "運営方針：価格・入り数の情報の出どころと掲載の決まり", policy, 1,
                                    "プライスログが価格・入り数・リコール情報をどこから集め、どう更新し、どんな決まりで載せているか。誤りを見つけたときの連絡先と、広告の扱いも載せています。",
                                    updated=updated, crumbs=[("運営方針", "policy/")]))
    disclaimer = f"""<h1>免責事項</h1>
<h2>掲載情報について</h2>
<p>掲載している価格・在庫・送料などは自動で取得したもので（取り方は<a href="../about/data/index.html">価格の取り方とデータの決まり</a>）、正確性・最新性・完全性を保証しません。価格・在庫・送料・ポイントは変わることがあるため、購入前に必ず販売ページでご確認ください。ガジェットの容量などは商品名から自動で読み取っているため、誤りを含むことがあります。</p>
<p>当サイトの情報を利用したことにより生じた損害について、当サイトは責任を負いかねます。</p>
{f"<h2>リコール情報について</h2><p>リコール情報は消費者庁リコール情報サイトの公表内容をもとにしています。当サイトに載っていないことは、リコールの対象でないことを意味しません。お持ちの製品が対象かどうか、回収・交換の方法は、必ずメーカーの案内でご確認ください。</p>" if rc else ""}
<h2>レビューではないこと</h2>
<p>当サイトは、商品を実際に購入・使用したレビューではありません。公開されている価格・スペック情報を自動で集計しています。</p>
<h2>リンク先について</h2>
<p>当サイトからリンクしている販売サイトなど外部サイトの内容、そこで提供される商品・サービスについて、当サイトは責任を負いません。購入や契約は、リンク先の条件をご確認のうえ、ご自身の判断で行ってください。</p>
<h2>著作権・商標について</h2>
<p>当サイトの文章・表の無断転載を禁止します。引用の際は、出典として当サイトへのリンクを明記してください。商品名・社名・ブランド名などの名称や商標は、それぞれの権利者に帰属し、当サイトは事実の説明のために記載しています。商品の画像は、Yahoo!ショッピングの API が提供する販売ページの画像を表示しています。{"リコール情報の画像は、消費者庁リコール情報サイトのもので、各ページに出典を記載しています。" if rc else ""}</p>
<p>権利者の方で、掲載内容に問題がある場合は、{ask}ご連絡ください。確かめたうえで、速やかに対応します。</p>
<h2>リンクについて</h2>
<p>当サイトへのリンクは自由です。ご連絡は不要です。</p>"""
    write("disclaimer/index.html", page(conf, "免責事項：掲載している価格・在庫・送料の扱いと責任の範囲", disclaimer, 1,
                                        "プライスログの掲載情報（価格・在庫・送料・リコール情報）の扱いと責任の範囲、リンク先、著作権・商標、当サイトへのリンクについて。",
                                        updated=updated, crumbs=[("免責事項", "disclaimer/")]))


_CONTACT_KINDS = ("記事・データの誤り", "価格・商品の掲載について", "広告・取材のご依頼", "その他")  # 受け口（pricelog-contact の worker/index.js）の KINDS と同じにする
_CONTACT_MSGS = {"ok": "お問い合わせを受け付けました。ありがとうございます。内容を確認のうえ、メールでご返信します。",
                 "invalid": "お名前・メールアドレス・お問い合わせ内容を確認してください。",
                 "busy": "短い時間に何度も送信されています。1分ほど待ってから、もう一度お試しください。",
                 "unavailable": "申し訳ありません。ただいまフォームを利用できません。時間をおいてお試しください。",
                 "fail": "送信できませんでした。通信状態を確認して、もう一度お試しください。",
                 "sending": "送信しています…", "send": "送信する"}


def _contact(conf, write, updated):
    """お問い合わせのページ（はまスタナビの /contact/ と同じ作り）。送信先は非公開リポジトリ pricelog-contact の Cloudflare Worker で、
    届いた内容はそのリポジトリの Issue になる。site.contact_endpoint（Worker のアドレス）が入るまでは作らない（動かないフォームを出さない）"""
    s = conf["site"]
    ep = (s.get("contact_endpoint") or "").rstrip("/")
    if not ep:
        return
    msgs = dict(_CONTACT_MSGS, spam=_CONTACT_MSGS["ok"])
    opts = "".join(f'<option value="{e(k)}">{e(k)}</option>' for k in _CONTACT_KINDS)
    css = (".cf{display:grid;gap:16px;max-width:640px;margin:18px 0 28px}.cf .hp{position:absolute;left:-9999px;width:1px;height:1px;overflow:hidden}"
           ".cf label{display:grid;gap:6px}.cf label>span{font-weight:700}.cf em{font-style:normal;font-size:.75rem;font-weight:700;color:#fff;background:#B3261E;border-radius:4px;padding:1px 6px;margin-left:8px;vertical-align:2px}"
           ".cf input,.cf select,.cf textarea{font:inherit;font-size:16px;width:100%;box-sizing:border-box;padding:10px 12px;border:1px solid var(--iline);border-radius:10px;background:var(--card);color:var(--ink)}"
           ".cf input,.cf select{min-height:48px}.cf small{color:var(--sub);font-size:.85rem}.cf .agree{margin:0;font-size:.9rem;color:var(--sub)}"
           ".cf button{font:inherit;font-weight:700;min-height:52px;border:0;border-radius:12px;background:var(--acc);color:#fff;cursor:pointer}.cf button:disabled{opacity:.6;cursor:wait}"
           ".cf .st{margin:0;padding:12px 14px;border-radius:10px;font-weight:700}.cf .st.ok{background:#E7F3EF;color:#0E4F4B}.cf .st.err{background:#FBEAE9;color:#8C1D18}")
    js = """<script>document.querySelectorAll('form[data-contact]').forEach(function(f){var m=JSON.parse(f.dataset.msgs),t=f.querySelector('input[name="t"]'),st=f.querySelector('.st'),b=f.querySelector('button[type="submit"]');t.value=String(Date.now());
function show(c,ok){st.hidden=false;st.textContent=m[c]||m.fail;st.className='st '+(ok?'ok':'err');}
var er=new URLSearchParams(location.search).get('error');if(er)show(er);
f.addEventListener('submit',function(ev){ev.preventDefault();b.disabled=true;b.textContent=m.sending;
fetch(f.action,{method:'POST',body:new FormData(f),headers:{Accept:'application/json'}}).then(function(r){return r.json().catch(function(){return{ok:false,code:'fail'}})}).then(function(d){
if(d.ok){f.querySelectorAll(':scope>label,.agree,button').forEach(function(x){x.hidden=true});show('ok',true);return;}show(d.code);b.disabled=false;b.textContent=m.send;
}).catch(function(){show('fail');b.disabled=false;b.textContent=m.send;});});});</script>"""
    body = f"""<style>{css}</style><h1>お問い合わせ</h1>
<p>価格・入り数・対応機種などデータの誤りのご指摘、掲載内容に関するご連絡、そのほかのお問い合わせは、下のフォームからお送りください。</p>
<form class="cf" method="post" action="{e(ep)}/api/contact" data-contact data-msgs="{e(json.dumps(msgs, ensure_ascii=False))}">
<input type="hidden" name="t" value="">
<p class="hp" aria-hidden="true"><label>Website <input type="text" name="website" tabindex="-1" autocomplete="off"></label></p>
<label><span>お名前<em>必須</em></span><input type="text" name="name" required maxlength="80" autocomplete="name"><small>ニックネームでもかまいません</small></label>
<label><span>メールアドレス<em>必須</em></span><input type="email" name="email" required maxlength="200" autocomplete="email" inputmode="email"><small>返信にだけ使います</small></label>
<label><span>お問い合わせの種類<em>必須</em></span><select name="kind" required>{opts}</select></label>
<label><span>対象のページのURL（わかれば）</span><input type="url" name="url" maxlength="300" placeholder="https://pricelog.jp/…"><small>価格やデータの誤りのときは、そのページのURL</small></label>
<label><span>お問い合わせ内容<em>必須</em></span><textarea name="message" required minlength="5" maxlength="4000" rows="7"></textarea></label>
<p class="agree">送信すると、<a href="../privacy/index.html">プライバシーポリシー</a>に同意したものとみなします。</p>
<p class="st" role="status" aria-live="polite" hidden></p>
<button type="submit">送信する</button>
</form>
<h2>お問い合わせの前に</h2>
<ul><li>商品の在庫・配送・返品など、ご購入に関するお問い合わせには、当サイトではお答えできません。購入したショップにお問い合わせください。</li>
<li>リコールの対象かどうかは、各ページの「公式の案内」（メーカー・消費者庁）でご確認ください。</li>
<li>返信には数日いただくことがあります。内容によってはお返事できない場合もあります。</li>
<li>いただいた個人情報の取り扱いは、<a href="../privacy/index.html">プライバシーポリシー</a>をご覧ください。</li></ul>{js}"""
    write("contact/index.html", page(conf, "お問い合わせ：価格・入り数などデータの誤りと掲載内容のご連絡", body, 1, "プライスログへのお問い合わせフォームです。価格・入り数などデータの誤りのご指摘、掲載内容に関するご連絡を受け付けています。",
                                     updated=updated, crumbs=[("お問い合わせ", "contact/")]))
    thanks = """<h1>お問い合わせを受け付けました</h1>
<p>ありがとうございます。内容を確認のうえ、メールでご返信します。返信には数日いただくことがあります。</p>
<p><a href="../../index.html">トップページへ戻る</a></p>"""
    write("contact/thanks/index.html", page(conf, "お問い合わせを受け付けました", thanks, 2, "お問い合わせありがとうございました", updated=updated,
                                            crumbs=[("お問い合わせ", "contact/"), ("受け付けました", "contact/thanks/")], noindex=True))

def _write(rel: str, text: str) -> None:
    p = SITE_DIR / rel
    if p.parent not in _DIRS:
        p.parent.mkdir(parents=True, exist_ok=True)
        _DIRS.add(p.parent)
    if rel.endswith(".html"):
        # 内部リンクの「index.html」を省いて、URLをきれいにする（ssd/index.html → ssd/）
        text = re.sub(r'href="((?:\.\./)*(?:[\w-]+/)*)index\.html"', lambda m: f'href="{m.group(1) or "./"}"', text)
        text = _head_meta(rel, text)
    late = [t for t in _LATE if t in text]
    for t in late:
        if _LATE[t]:
            text = text.replace(t, _LATE[t])
    if not any(not _LATE[t] for t in late):
        p.write_text(text, encoding="utf-8")
        return
    data = text.encode("utf-8").replace(b"\n", os.linesep.encode())  # write_text と同じ改行（Windows では CRLF）
    offs = [(m.start(), m.group().decode()) for m in re.finditer("|".join(re.escape(t) for t in late if not _LATE[t]).encode(), data)]
    p.write_bytes(data)
    _PENDING.append((p, offs))


CSS = """
p.small a[style*="inline-block;padding:3px 0"]{padding:5px 0!important}
a.pklink{font-weight:700}@media(max-width:600px){a.pklink{display:inline-block;padding:7px 0;min-height:32px;box-sizing:border-box}}
@media(max-width:600px){a.tap,p.ans1>a{display:inline-block;padding:4px 0;min-height:32px;box-sizing:border-box}}
.mlst{list-style:none;margin:0 0 1em;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:0 14px}.mlst a{display:flex;align-items:center;min-height:40px;font-size:.92rem;text-decoration:none;overflow-wrap:anywhere}.sibs{margin-top:.6em}.sibs a{justify-content:space-between;gap:12px}.sibs span{white-space:nowrap;font-weight:400;font-size:.9rem;color:var(--sub)}
.amz{border:1px dashed #d9d2c5;border-radius:10px;padding:10px 14px;margin:1em 0}.amz p{margin:.5em 0 0}
.buy.sm{padding:3px 10px;font-size:.8rem;margin-top:2px}.list td a.buy{display:inline-block;min-width:0;white-space:nowrap}.answer h2{margin:.2em 0 .3em;font-size:1.1rem}.answer li{margin-bottom:.45em}
.amzcta{background:#fff8ec;border:1px solid #f3d9a4;border-radius:10px;padding:12px 16px;margin:1em 0}.amzcta p{margin:.5em 0 0}
.amzbtn{display:inline-block;background:#232f3e;color:#fff;text-decoration:none;padding:10px 20px;border-radius:6px;font-weight:700}.amzbtn:hover{background:#37475a}
.amzcta p.small a{margin-right:.8em}
.rktbtn{display:inline-block;background:#bf0000;color:#fff;text-decoration:none;padding:10px 20px;border-radius:6px;font-weight:700;margin:4px 0}.amzbtn,.amz .buy{margin:4px 8px 4px 0}.rktbtn:hover{background:#9c0000}.amzlink a.rktlink{margin-top:8px}
.list td a.amzmini,a.amzmini{display:inline-block;min-width:0;margin-top:4px;font-size:.8rem;color:#232f3e;border:1px solid #c9ced6;border-radius:5px;padding:2px 8px;text-decoration:none}a.amzmini:hover{background:#f3f4f6}
.amzlink{margin:.8em 0 0}.amzlink a{display:inline-block;border:1px solid #232f3e;color:#232f3e;text-decoration:none;padding:6px 14px;border-radius:6px;font-weight:700;background:#fff}.amzlink a:hover{background:#f4f1ea}
.list .rank{width:2.6em;text-align:center;font-weight:700;color:#5f5a52;padding-left:6px;padding-right:6px}
.list td.r1{color:#fff;background:#d4a017}.list td.r2{color:#fff;background:#8d99a6}.list td.r3{color:#fff;background:#b87333}
.summary{background:#eaf3f5;border:1px solid #c5dde3;border-radius:10px;padding:12px 16px;margin:1em 0}.summary ul{margin:.4em 0 0;padding-left:1.2em}
.diagram{margin:1.2em 0}.diagram svg{width:100%;height:auto;max-width:680px;display:block}.diagram figcaption{font-size:.85rem;color:#5f5a52;margin-top:4px}
.diagram .t{font-size:13px;fill:#27241f}.diagram .s{font-size:11.5px;fill:#5f5a52}.diagram .b1{fill:#0f5f73}.diagram .b2{fill:#5d9fb0}.diagram .b3{fill:#c5dde3}.diagram .ok{fill:#2f9e6e}.diagram .warn{fill:#e0a526}.diagram .ng{fill:#d1495b}
.guide{line-height:1.85}.guide h1{font-size:1.5rem;line-height:1.4}.guide h2{font-size:1.2rem;margin-top:2em;border-left:4px solid #0f5f73;padding-left:10px}
.guide table{border-collapse:collapse;margin:1em 0;width:100%}.guide th,.guide td{border:1px solid #e7e2d8;padding:6px 10px;text-align:left;font-size:.92rem}.guide th{background:#f7f5f0}
.guide .note{background:#f7f5f0;border-radius:8px;padding:10px 14px;font-size:.92rem}.guidelist{padding-left:1.2em;line-height:1.9}.guidelist li{margin-bottom:10px}
.guide .points{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin:1.2em 0}.guide .points>div{background:var(--card);border:1px solid var(--line);border-top:4px solid var(--acc);border-radius:10px;padding:12px 14px;line-height:1.6}.guide .points .n{display:inline-block;width:26px;height:26px;border-radius:50%;background:var(--acc);color:#fff;text-align:center;font-weight:900;line-height:26px;margin-right:6px;font-size:.9rem}.guide .points b{font-size:1.02rem}.guide .points p{margin:.4em 0 0;font-size:.9rem;color:var(--sub)}.guide .pointshead{font-weight:900;margin:1.4em 0 -.4em;color:var(--acc)}
.guide .toc{background:var(--ibg);border:1px solid var(--line);border-radius:10px;padding:10px 16px;margin:1.2em 0;font-size:.92rem}.guide .toc ol{margin:.3em 0 0;padding-left:1.4em;line-height:1.9}
.guide .steps{display:flex;gap:8px;flex-wrap:wrap;margin:1em 0;padding:0;list-style:none;counter-reset:st}.guide .steps li{flex:1 1 140px;background:#eaf3f5;border-radius:8px;padding:10px 12px;line-height:1.5;font-size:.9rem;counter-increment:st}.guide .steps li::before{content:"STEP " counter(st);display:block;font-size:.72rem;font-weight:900;color:var(--acc);letter-spacing:.05em}.guide .steps li b{display:block;font-size:1rem}
.gwrap{max-width:760px}.gside{margin-top:2em}.gside .sidetoc{display:none}.gside .sbx,.gside .toc{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 16px;margin:0 0 14px;font-size:.92rem;line-height:1.6}
.gside .sbx a{display:block;padding:9px 0;border-top:1px solid var(--line);font-weight:700}.gside .sbx b{display:block;padding-bottom:6px}.gside .toc ol{margin:.4em 0 0;padding-left:1.4em}.gside .toc li{margin:7px 0}
@media(min-width:1080px){.gwrap{max-width:none;display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:36px;align-items:start}.gside{margin-top:0;position:sticky;top:16px;max-height:calc(100vh - 32px);overflow:auto;scrollbar-width:thin}.gside .sidetoc{display:block}.gwrap .guide .toc{display:none}}
.ftoc{margin:16px 0;padding:14px 16px;background:var(--card);border:1px solid var(--line);border-radius:12px}.ftoc>b{font-size:1.05rem}.ftoc>.small{margin:2px 0 8px}
.ftoc summary,.ftoc .tl{margin:0;display:flex;align-items:center;gap:8px;min-height:46px;border-top:1px solid var(--line);font-weight:700;cursor:pointer;list-style:none;color:var(--ink);text-decoration:none}.ftoc summary::-webkit-details-marker{display:none}
.ftoc summary:after{content:"＋";margin-left:auto;color:var(--acc)}.ftoc details[open] summary:after{content:"－"}.ftoc .tl:after{content:"›";margin-left:auto;color:var(--acc)}.ftoc .subtoc{margin:0 0 14px}.ftoc .subtoc a{margin:0}
h2[id],h3[id],h4[id],tr[id],#toc{scroll-margin-top:12px}h4{font-size:1.02rem;margin:1.6em 0 .5em}
.totoc{position:fixed;right:14px;bottom:18px;z-index:20;display:inline-flex;align-items:center;min-height:44px;padding:0 16px;border-radius:999px;background:var(--acc);color:#fff;font-weight:700;font-size:.9rem;text-decoration:none;box-shadow:0 2px 10px rgba(0,0,0,.25)}.totoc[hidden]{display:none}
.gbar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:12px 0 16px;padding:10px 12px;background:var(--ibg);border:1px solid var(--line);border-radius:12px;font-size:.92rem}.gbar b{flex:0 0 auto;color:var(--sub)}
.gbar a{margin:0;max-width:100%;white-space:normal;display:inline-flex;align-items:center;min-height:44px;padding:4px 14px;background:var(--card);border:1px solid var(--line);border-radius:10px;font-weight:700;line-height:1.4}
.guide .vs{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin:1em 0}.guide .vs>div{border:1px solid var(--line);border-radius:10px;padding:10px 12px;background:var(--card);line-height:1.55;font-size:.9rem}.guide .vs h3{margin:0 0 .3em;font-size:1rem}.guide .vs .tag{display:inline-block;font-size:.75rem;font-weight:700;border-radius:999px;padding:1px 8px;background:#eaf3f5;color:var(--acc);margin-bottom:4px}.guide .vs ul{margin:.3em 0 0;padding-left:1.1em}
.guide .tip,.guide .warnbox{border-radius:10px;padding:10px 14px 10px 44px;margin:1em 0;position:relative;line-height:1.65;font-size:.94rem}.guide .tip{background:#eef7f1;border:1px solid #cfe6d7}.guide .tip::before{content:"✓";position:absolute;left:15px;top:9px;font-weight:900;color:#2f9e6e;font-size:1.1rem}.guide .warnbox{background:#fff6e6;border:1px solid #f3d9a4}.guide .warnbox::before{content:"!";position:absolute;left:14px;top:11px;width:20px;height:20px;border-radius:50%;background:#e0a526;color:#fff;text-align:center;font-weight:900;line-height:20px;font-size:.85rem}.guide .tip ul,.guide .warnbox ul{margin:.2em 0 0;padding-left:1.1em}
.guide .formula{background:var(--card);border:2px dashed var(--acc);border-radius:10px;padding:10px 14px;text-align:center;font-weight:900;font-size:1.05rem;margin:1em 0}
.guide details.more{border:1px solid var(--line);border-radius:8px;padding:6px 12px;margin:1em 0;background:var(--ibg)}.guide details.more>summary{cursor:pointer;font-weight:700;color:var(--acc)}
.guide .cta{display:inline-block;background:var(--acc);color:#fff;border-radius:8px;padding:10px 18px;font-weight:700;text-decoration:none;margin:4px 6px 4px 0}.guide .cta:hover{background:var(--acch);color:#fff}.guide .cta.sub{background:var(--card);color:var(--acc);border:1px solid var(--acc)}
.guide .bars{margin:.4em 0;display:flex;flex-direction:column;gap:10px}.guide .bar{display:grid;grid-template-columns:minmax(110px,200px) 1fr;gap:10px;align-items:center;font-size:.9rem;line-height:1.4}.guide .bar .tr{display:flex;align-items:center;gap:8px;min-width:0}.guide .bar .track{flex:1;min-width:0}.guide .bar i{display:block;height:22px;border-radius:4px;background:#0f5f73}.guide .bar i.c2{background:#5d9fb0}.guide .bar i.c3{background:#9fc6d0}.guide .bar i.cw{background:#e0a526}.guide .bar .track.stack{display:flex}.guide .legend{font-size:.82rem;color:var(--sub);margin-top:6px}.guide .legend i{display:inline-block;width:12px;height:12px;border-radius:3px;vertical-align:-1px;margin:0 4px 0 10px;background:#0f5f73}.guide .legend i.c3{background:#9fc6d0}.guide .legend i.cw{background:#e0a526}.guide .bar em{flex:none;width:7.2em;font-style:normal;font-weight:700;font-size:.88rem}.guide .bar em small{display:block;font-weight:400;color:var(--sub)}@media(max-width:600px){.guide .bar{grid-template-columns:1fr;gap:2px}}
.guide .flow{margin:.4em 0;text-align:center}.guide .fbox{display:block;margin:0;background:var(--card);border:1.5px solid #9cc3cc;border-radius:10px;padding:10px 12px;line-height:1.5;font-size:.92rem}.guide .fbox.q{background:#eaf3f5;font-weight:700}.guide .farrow{color:#7a8a90;line-height:1.7;font-size:.9rem}.guide .fsplit{display:grid;grid-template-columns:1fr 1fr;gap:10px}.guide .fsplit>div>span{display:block;color:var(--sub);font-size:.85rem;font-weight:700;line-height:1.9}.guide .fbox.ans b{display:block;color:#0f5f73}.guide .fbox.ans span{display:block;font-size:.85rem;color:var(--sub)}
.guide .bits{display:flex;gap:4px;margin:6px 0}.guide .bits i{width:24px;height:24px;border-radius:4px;background:#5d9fb0}.guide .bits.q i{background:#9fc6d0}
.guide figure.diagram{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}.guide figure.diagram figcaption{margin-top:8px}
.diagram .w{font-size:12px;fill:#fff;font-weight:700}.diagram .box{fill:#fff;stroke:#9cc3cc;stroke-width:1.5}.diagram .ln{stroke:#7a8a90;stroke-width:1.5;fill:none}.diagram .hd{font-size:14px;font-weight:700;fill:#0f5f73}
*{box-sizing:border-box}body{margin:0;font-family:"Noto Sans JP",system-ui,-apple-system,"Hiragino Sans","Yu Gothic UI",sans-serif;color:#27241f;background:#f7f5f0;line-height:1.65}
a{color:#0f5f73}.wrap{max-width:980px;margin:0 auto;padding:0 16px}
header{background:#fff;border-top:3px solid #0f5f73;border-bottom:1px solid #e7e2d8}header .wrap{display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between;padding-top:12px;padding-bottom:12px}
.logo{font-weight:700;color:#0f5f73;text-decoration:none;font-size:1.05rem}nav a{margin-left:14px;text-decoration:none;font-size:.92rem}
.pr{font-size:.78rem;color:#6e685f;padding-top:8px}
main{padding-top:8px;padding-bottom:40px}h1{font-size:1.45rem;line-height:1.4}h2{font-size:1.15rem;margin-top:2em;border-left:4px solid #0f5f73;padding-left:8px}.subh{font-size:1rem;margin:1.1em 0 .5em}.subh a{color:inherit}
.hero{background:#fff;border:1px solid #e7e2d8;border-radius:10px;padding:16px 20px;margin-top:12px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}
.entry{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-top:12px}.entry .card{padding:10px 14px}.entry .card h3{font-size:1rem}.entry .card p{margin:.3em 0 0}
.card{display:block;background:#fff;border:1px solid #e7e2d8;border-radius:10px;padding:14px 16px;color:inherit;text-decoration:none}.card:hover{border-color:#0f5f73}.card h3{margin:0}
.deal{background:#fff;border:1px solid #e7e2d8;border-radius:8px;padding:10px 14px;margin-bottom:8px}
.recall{border:2px solid #c62828;background:#fff7f6;border-radius:8px;padding:10px 12px;margin:10px 0}.recall h3{margin:0 0 6px;font-size:15px;color:#b71c1c}.recall dl{margin:0;display:grid;grid-template-columns:5.5em 1fr;gap:2px 8px;font-size:14px}.recall dt{color:#666}.recall dd{margin:0;overflow-wrap:anywhere}.recall ul{margin:0;padding-left:1.2em;font-size:14px;overflow-wrap:anywhere}.recall .note{font-size:13px;margin:8px 0 0}.recall .src{font-size:11px;color:#777;margin:6px 0 0;overflow-wrap:anywhere}.recall.rclist{padding:8px 12px}.rclist summary{cursor:pointer;font-weight:700;font-size:15px;color:#b71c1c}.rclist .rcopen{font-weight:400;font-size:13px;color:#666}.rclist[open] .rcopen{display:none}.rclist ul{margin-top:6px}.btn-recall{display:inline-block;background:#fff;color:#b71c1c;border:2px solid #b71c1c;border-radius:6px;padding:10px 16px;font-weight:700;text-decoration:none}
.badge{display:inline-block;font-size:.75rem;padding:1px 8px;border-radius:999px;background:#f1ede5;color:#4a453d;white-space:nowrap}
.mfind{margin:1.2em 0;padding:16px 18px;background:var(--card);border:2px solid var(--acc);border-radius:14px}.mfind .mhead{margin:0 0 4px;padding:0;border:0;font-size:1.15rem;line-height:1.45}.mfind .mwhat{font-size:.95rem}.mfind .sbox{flex-wrap:wrap;gap:8px;margin:.7em 0 .4em}.mfind .sbox label{flex:0 0 100%;font-weight:700;font-size:.92rem}.mfind .sbox input{flex:1 1 180px}@media(max-width:480px){.mfind .sbox button{flex:1 1 100%}}.mfind p{margin:.4em 0}.mfind ul:not(.plain){margin:.3em 0;padding-left:1.3em}.mcard{background:#fff;border:1px solid #0E6B66;border-radius:14px;padding:10px 16px;margin:.6em 0;overflow-wrap:anywhere}
ul.plain{list-style:none;padding:0;margin:0}ul.plain li{margin:2px 0 8px}
.list.compat{min-width:0}.list.compat td{vertical-align:top}.list.compat td:first-child{width:34%;overflow-wrap:anywhere}.list.compat td a{display:inline;min-width:0}.list.compat td a.buy{display:inline-block;margin-top:6px}
.badge.good{background:#e3f4e8;color:#1e7b3c}.badge.bad{background:#fde8e8;color:#a40e26}
.price{font-size:1.25rem;font-weight:700;color:#c0392b;margin:.2em 0}.unit{font-size:.85rem;color:#5f5a52;font-weight:400}.down{color:#1e7b3c}
main{overflow-wrap:break-word}.muted,.ms{color:#6e685f}.small,.ms{font-size:.8rem}.bundle{display:block;width:fit-content;margin-top:2px;padding:0 .4em;font-size:.72rem;color:#2e6b3a;background:#eaf4ec;border:1px solid #b9d9c0;border-radius:3px;cursor:help}.crumb{font-size:.85rem;margin:.8em 0;color:#6e685f}
.tablewrap{overflow-x:auto}.swipehint{margin:.6em 0 -.6em;font-size:.82rem;font-weight:700;color:var(--acc);text-align:center}
table{border-collapse:collapse;width:100%;background:#fff}
.list th,.list td{border-bottom:1px solid #efebe3;padding:8px 6px;font-size:.88rem;vertical-align:middle}.list th{text-align:left;color:#5f5a52;font-weight:600;white-space:nowrap}
.list{min-width:680px}.list td a{display:block;min-width:240px}
.diagram svg.chart-sp{display:none}@media (max-width:600px){.diagram svg.chart-pc{display:none}.diagram svg.chart-sp{display:block}}.diagram .chart-sp .ax{font-size:13px}
.allo-sp{display:none}@media (max-width:600px){.list.allo{min-width:0}.list.allo .pc,.list.allo .thumb{display:none}.list.allo td a{min-width:0}.list.allo .allo-sp{display:block;margin-top:4px}.list.allo .allo-sp .badge{white-space:normal}.list.hubt .badge{white-space:normal}.list.allo th,.list.allo td{padding:8px 4px}}
.num{text-align:right;white-space:nowrap}table{font-variant-numeric:tabular-nums}h1,h2,h3,.logo,nav,.summary b{font-feature-settings:"palt"}.thumb{width:56px}
.spec th,.spec td{border:1px solid #e7e2d8;padding:6px 10px;text-align:left;font-size:.9rem}.spec th{background:#f7f5f0;width:34%}
.itemhead{display:flex;gap:16px;align-items:flex-start;background:#fff;border:1px solid #e7e2d8;border-radius:10px;padding:16px}.itemhead h1{font-size:1.15rem;margin:0 0 .3em}
img{border-radius:6px;object-fit:contain;background:#fff}.noimg{background:#efebe3;border-radius:6px}
.buy:hover{background:#9a3412}.buy{display:inline-block;margin-top:6px;background:#c2410c;color:#fff;text-decoration:none;padding:8px 18px;border-radius:6px;font-weight:700}
.chart{width:100%;height:auto;background:#fff;border:1px solid #e7e2d8;border-radius:10px}
.chart .grid{stroke:#efebe3}.chart .ax{font-size:11px;fill:#6e685f}.chart .line{fill:none;stroke:#0f5f73;stroke-width:2}.chart .area{fill:#0f5f73;opacity:.08}
.chart .lowdot{fill:#1e7b3c}.chart .curdot{fill:#c0392b}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-top:10px}.stats div{background:#fff;border:1px solid #e7e2d8;border-radius:8px;padding:8px;text-align:center}.stats span{display:block;font-size:.75rem;color:#6e685f}
footer{border-top:1px solid #e7e2d8;background:#fff;font-size:.8rem;color:#5f5a52;padding:12px 0}.fnav a{margin-right:14px;white-space:nowrap}
.sbox{display:flex;gap:6px;max-width:30em;margin:.6em 0}.sbox input{flex:1;min-width:0;padding:8px;font-size:1rem;border:1px solid #cfc8bb;border-radius:6px}.sbox[hidden]{display:none}.sbox button{padding:8px 14px;font-size:1rem;border:0;border-radius:6px;background:#0f5f73;color:#fff}
h2 a{color:inherit;text-decoration:none}nav a{white-space:nowrap}
@media(max-width:600px){.stats,.entry{grid-template-columns:repeat(2,1fr)}nav a{margin:0 10px 0 0}.itemhead{flex-direction:column}}
/* 0e: 見た目の基準（参考デザインの値） */
:root{--bg:#F6F5F1;--card:#FFFFFF;--line:#E2E0D8;--iline:#CFCCC2;--ibg:#FBFAF7;--ink:#1C1F23;--sub:#4A5058;--acc:#0E6B66;--acch:#09504C}
body{font-family:"Zen Kaku Gothic New",system-ui,-apple-system,"Hiragino Sans","Yu Gothic UI",sans-serif;color:var(--ink);background:var(--bg);line-height:1.8;font-weight:400}
a{color:var(--acc)}a:hover{color:var(--acch)}
:focus-visible{outline:3px solid var(--acc);outline-offset:2px}
.wrap{max-width:1160px;padding:0 24px}
h1,h2,h3{font-weight:900;line-height:1.33}h1{font-size:1.75rem}
h2{border-left:0;padding-left:0;font-size:1.3rem;margin-top:2.2em;padding-bottom:6px;border-bottom:1px solid var(--line)}
.guide h2{border-left:0;padding-left:0;padding-bottom:6px;border-bottom:1px solid var(--line)}.guide h1{line-height:1.33}
header{background:var(--card);border-top:0;border-bottom:1px solid var(--line)}header .wrap{padding-top:14px;padding-bottom:14px}
.logo{font-weight:900;letter-spacing:.04em;color:var(--ink);font-size:1.2rem}
header nav a{font-weight:700;color:var(--ink)}header nav a:hover{color:var(--acc)}
.pr{color:var(--sub);font-size:.78rem}.muted,.ms,.crumb,.unit,.stats span{color:var(--sub)}
main{padding-bottom:64px}
.hero{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:28px 24px;margin-top:16px}
.hero h1{font-size:2.75rem;line-height:1.3;margin:0 0 .3em}
.card,.deal,.itemhead,.stats div,.chart{background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:none}
.card{padding:18px 20px}.card:hover{border-color:var(--acc)}.entry .card{padding:16px 18px}.deal{padding:16px 20px}.itemhead{padding:20px 24px}.stats div{padding:12px}
.badge{font-size:12px;font-weight:700;padding:4px 10px;border-radius:999px;background:#F0EEE8;color:var(--sub);line-height:1.4}
li>.badge{white-space:normal}
.badge.good{background:#E3F1EF;color:#0B5753}.badge.bad{background:#FBE9DD;color:#9A4313}
.price{font-weight:900;color:#B3261E}.itemhead .price{font-size:1.75rem;line-height:1.3}.down{color:#0B5753}
.tablewrap{border:1px solid var(--line);border-radius:14px;background:var(--card);margin:1em 0}.tablewrap>table{background:transparent}
.list th{background:var(--ibg);font-size:12px;font-weight:700;color:var(--sub)}.list th,.list td{border-bottom:1px solid var(--line)}
.list tr:last-child td{border-bottom:0}
.list .rank{color:var(--sub)}.list td.r1{background:#8A6100}.list td.r2{background:#5A6069}.list td.r3{background:#8E4A1C}
.spec th,.spec td,.guide th,.guide td{border-color:var(--line)}.spec th,.guide th{background:var(--ibg);color:var(--sub);font-weight:700}
.summary{background:#E3F1EF;border:1px solid #BFDCD8;border-radius:16px;padding:18px 22px}
.guide .note{background:var(--ibg);border:1px solid var(--line);border-radius:14px}
.buy{min-height:44px;line-height:28px;border-radius:12px;padding:8px 20px}.buy.sm{min-height:0;line-height:1.5;border-radius:8px}
.sbox input{min-height:44px;border:1px solid var(--iline);background:var(--ibg);border-radius:12px;padding:8px 12px}
.sbox button{min-height:44px;border-radius:12px;background:var(--acc);font-weight:700;padding:8px 18px}.sbox button:hover{background:var(--acch)}
.chart .line{stroke:var(--acc)}.chart .area{fill:var(--acc)}.chart .lowdot{fill:#0B5753}.chart .grid{stroke:var(--line)}.chart .ax{fill:var(--sub)}
footer{border-top:1px solid var(--line);background:var(--card);color:var(--sub);padding:24px 0}
.subh{font-weight:900}.entry>*,.cards>*{min-width:0;overflow-wrap:anywhere}.entry .card a{white-space:normal}
@media(max-width:600px){.hero h1{font-size:1.9rem}.hero{padding:20px 18px}h1{font-size:1.45rem}}
.band{background:#1C1F23;color:#C9CDD2;padding:56px 0;margin-top:56px}.band h2{color:#fff;border:0;margin:0 0 20px;padding:0;font-weight:900}
.band ol{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(3,1fr);gap:24px}.band li{min-width:0}
.band .st{display:block;color:#7FD1C9;font-weight:700;font-size:13px;letter-spacing:.04em;margin-bottom:6px}.band b{color:#fff;display:block;font-size:1.05rem;margin-bottom:4px}.band p{margin:0;line-height:1.8}
@media(max-width:700px){.band ol{grid-template-columns:1fr;gap:18px}.band{padding:40px 0}}
.diagram figcaption{color:var(--sub)}.diagram .t{fill:#1C1F23}.diagram .s{fill:#4A5058}.diagram .b1{fill:#0E6B66}.diagram .b2{fill:#5FA39D}.diagram .b3{fill:#CFE6E3}.diagram .ok{fill:#1E8A5E}.diagram .warn{fill:#D9961A}.diagram .ng{fill:#C0392B}
.entry{grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-top:16px;margin-bottom:48px}
.entry .card{padding:18px 20px 8px}.entry .card:hover{border-color:var(--line)}.entry .card h3{font-size:1.05rem;margin:0}
.entry .edesc{margin:4px 0 8px;font-size:.82rem;color:var(--sub);line-height:1.6}
.entry .elinks{list-style:none;margin:0;padding:0}.entry .elinks li{border-top:1px solid var(--line)}
.entry .elinks a{margin:0;white-space:normal;display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:44px;font-weight:700;font-size:.92rem;text-decoration:none;line-height:1.5}
.entry .elinks a::after{content:"›";color:var(--sub);font-weight:400}.entry .elinks a:hover{color:var(--acch)}
@media(max-width:900px){.entry{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:520px){.entry{grid-template-columns:1fr}}
.subtoc{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0 4px}.subtoc a{white-space:normal;max-width:100%;display:inline-flex;align-items:center;min-height:40px;padding:0 14px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--ink);font-weight:700;font-size:.88rem;text-decoration:none;margin:0}.subtoc a:hover{border-color:var(--acc);color:var(--acc)}
h2.subh,h3.subh{scroll-margin-top:12px}h3.subh{font-size:1.1rem;margin:1.6em 0 .6em}h2.subh .muted,h3.subh .muted{font-weight:400}
.subtile h3{font-size:1.02rem;margin:0 0 4px}.subtile p{margin:0;line-height:1.6}
.gcards{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(320px,100%),1fr));gap:12px}.gcards>*{min-width:0}
.gcard{display:grid;grid-template-columns:64px minmax(0,1fr);gap:14px;align-items:start;padding:16px 18px}
.gpic{width:64px;height:64px;border-radius:12px;background:var(--bg);display:flex;align-items:center;justify-content:center;overflow:hidden}
.gpic img{width:64px;height:64px;object-fit:contain;background:#fff}.gemo{font-size:1.6rem;line-height:1}
.gmeta{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;margin:0 0 4px;font-size:.78rem;color:var(--sub)}
.gtag{display:inline-block;padding:1px 9px;border:1px solid var(--line);border-radius:999px;font-weight:700;color:var(--acc);background:var(--card)}
.gcard h3{font-size:1rem;line-height:1.5;margin:0;overflow-wrap:anywhere}
.gdesc{margin:4px 0 0;font-size:.84rem;line-height:1.6;color:var(--sub);display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}
.fbox{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin:8px 0 18px;padding:14px 18px;background:var(--card);border:1px solid var(--line);border-radius:14px}
.fbox[hidden],.ser[hidden],tr[hidden]{display:none}.fbox label{font-weight:700;font-size:.92rem}
.fbox input{flex:1 1 220px;max-width:420px;min-height:44px;border:1px solid var(--iline);background:var(--ibg);border-radius:12px;padding:8px 12px;font:inherit;color:var(--ink)}
section.ser,#calc,#trend{scroll-margin-top:12px}
.zone{padding:56px 0;background:var(--card);box-shadow:0 0 0 100vmax var(--card);clip-path:inset(0 -100vmax)}.zone.alt{background:var(--bg);box-shadow:0 0 0 100vmax var(--bg)}
.zone>h2:first-child{margin-top:0}.zone>:last-child{margin-bottom:0}main>.zone:last-child{margin-bottom:-64px}
.subtoc+.clist{margin-top:14px}.clist{display:flex;flex-direction:column;gap:10px}.crumb a{white-space:normal;overflow-wrap:anywhere}
.sibs.peers a{flex-direction:column;align-items:flex-start;justify-content:center;gap:2px;padding:8px 0;line-height:1.5}.list.nedan{min-width:0}.list.nedan th,.list.nedan td{text-align:right;white-space:nowrap;padding:8px 10px}.list.nedan th:first-child,.list.nedan td:first-child{text-align:left}@media(max-width:600px){.list.nedan th,.list.nedan td{padding:8px 5px;font-size:.82rem}.list.nedan th{white-space:normal;font-size:12px}}
.clist .crow{display:grid;grid-template-columns:80px minmax(0,1fr) minmax(150px,auto);gap:18px;align-items:center;padding:14px 20px}
.crow>img,.crow>.noimg{width:80px;height:80px;object-fit:contain;background:#fff;border-radius:10px}.cards .crow>img,.cards .crow>.noimg{width:64px;height:64px;margin-bottom:8px}
.crow h3{margin:0;font-size:1.05rem;line-height:1.45}.crow .cmain p{margin:4px 0 0}
.cprice{display:flex;flex-direction:column;gap:2px;line-height:1.4}.cprice b{font-size:1.35rem;font-weight:900;color:var(--ink)}
.clist .cprice{text-align:right;align-items:flex-end;max-width:280px}.cards .cprice{margin-top:10px}
@media(max-width:600px){.clist .crow{grid-template-columns:64px minmax(0,1fr);gap:12px;padding:12px 14px}.clist .crow>img,.clist .crow>.noimg{width:64px;height:64px}
.clist .cprice{grid-column:2;text-align:left;align-items:flex-start;max-width:none}.cprice b{font-size:1.2rem}}
.list td.thumb img{object-fit:contain;background:#fff;border-radius:8px;display:block}.list td.thumb .noimg{border-radius:8px}
.caphead{display:flex;gap:20px;align-items:center;margin-top:8px}.caphead h1{margin:0;min-width:0}
.caphead>img,.caphead>.noimg{flex:none;border:1px solid var(--line);border-radius:14px;background:#fff;object-fit:contain;padding:6px}
@media(max-width:520px){.caphead{gap:14px}.caphead>img,.caphead>.noimg{width:84px;height:84px;padding:4px}}
"""

CSS += design.CSS
CSS_VER = _css_ver()
