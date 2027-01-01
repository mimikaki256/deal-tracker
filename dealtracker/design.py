"""見た目の部品（2026-12-16 のデザイン）：ロゴ、ジャンルの色とアイコン、トップの絵、「きょうの最安」のカード。

- ジャンルは 6 つ（GENRES）。大分類 daily は中分類（食品・飲料／お酒／日用品／ペット）で分ける
- 一覧ページの先頭の大きなカード（answer）は、そのページの商品どうしが「どれを買ってもよい」ときだけ出す（answer_mode）。
  本体の型番で買う物が決まる消耗品は、最安の 1 つを大きく出すと別の機種用を買うおそれがあるので、型番の入力欄を先頭にする
- 「おすすめ」「人気」とは書かない。価格は取得できた出品の中での単位あたりの最安
"""
from __future__ import annotations

import hashlib
import html
import re
from datetime import date

from .common import shop_html  # 店名（ネットスーパーの印もここで付く）

GENRES = {
    "gadget": {"name": "ガジェット", "c": "#2B5FB0", "b": "#E5EDF9", "url": "gadget/", "ex": "SSD・充電器など",
              "svg": '<path d="M7 3h7l4 4.500V19a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"/><path d="M8.500 6.500v3M11.500 6.500v3M14.500 7.500v2M8.500 16.500h6"/>'},
    "food": {"name": "食品・飲料", "c": "#B9560F", "b": "#FCEBDB", "url": "daily/food/", "ex": "水・コーヒーなど",
            "svg": '<path d="M9 3h6M10 3v3.5L7.5 10v9.5A1.5 1.5 0 0 0 9 21h6a1.5 1.5 0 0 0 1.5-1.5V10L14 6.5V3M7.5 13h9"/>'},
    "sake": {"name": "お酒", "c": "#8A6A00", "b": "#FBF0CC", "url": "daily/sake/", "ex": "ビール・缶チューハイなど",
            "svg": '<path d="M6 8h9v11a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V8ZM15 11h2.500a1.500 1.500 0 0 1 1.500 1.500v3a1.500 1.500 0 0 1-1.500 1.500H15M9 12v5M12 12v5M6 8a2.500 2.500 0 0 1 1-4.500 3 3 0 0 1 5-.5 2.500 2.500 0 0 1 3 5"/>'},
    "home": {"name": "日用品", "c": "#0E6B66", "b": "#DCEFEB", "url": "daily/home/", "ex": "洗剤・紙製品など",
            "svg": '<path d="M8 9h8l1.5 3v7.5A1.5 1.5 0 0 1 16 21H8a1.5 1.5 0 0 1-1.5-1.5V12L8 9ZM10 9V5.5h4.5L17 7M10 3h4"/>'},
    "pet": {"name": "ペット", "c": "#A23C66", "b": "#F9E4EC", "url": "daily/pet/", "ex": "おやつ・猫砂など",
           "svg": '<g fill="currentColor" stroke="none"><circle cx="5" cy="11" r="2.1"/><circle cx="19" cy="11" r="2.1"/><circle cx="9" cy="6" r="2.1"/><circle cx="15" cy="6" r="2.1"/></g><path d="M12 11.5c-2.6 0-5 2.8-5 5.2 0 1.6 1.3 2.6 2.8 2.3 1.500-.3 2.900-.3 4.400 0 1.500.3 2.800-.7 2.800-2.300 0-2.400-2.400-5.200-5-5.200Z"/>'},
    "kaden": {"name": "家電", "c": "#5F4AA6", "b": "#ECE8F8", "url": "kaden/", "ex": "シェーバー・インクなど",
             "svg": '<rect x="5" y="3" width="14" height="18" rx="2.5"/><circle cx="12" cy="13" r="4.2"/><path d="M8.500 6.200h3M12 10.600v2.400l1.700 1"/>'},
}
LOGO = '''<svg class="mark" viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" rx="10" fill="#0E6B66"/><path d="M8 12h7v7h7v6h6" fill="none" stroke="#fff" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"/><circle cx="30.5" cy="27.5" r="4.2" fill="#FFC94A"/></svg>'''
# ブラウザのタブ用（16px でも見えるように、LOGO より線を太く、段を少なくしている）。static/ の favicon.ico・apple-touch-icon.png も同じ絵
FAVICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40"><rect width="40" height="40" rx="9" fill="#0F7A73"/>'
           '<path d="M7.5 10.5h8.5v9h9v8.5h4" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>'
           '<circle cx="30" cy="28.5" r="6" fill="#FFC94A"/></svg>')
ART = '''<svg class="art" viewBox="0 0 430 270" role="img" aria-label="価格が下がっていくグラフと値札の絵">
<ellipse cx="215" cy="252" rx="196" ry="10" fill="#BFDDD5"/>
<rect x="46" y="26" width="300" height="184" rx="18" fill="#fff" stroke="#B9D6CE" stroke-width="2"/>
<g stroke="#E4EEEA" stroke-width="2"><path d="M68 70h256M68 110h256M68 150h256"/></g>
<path d="M70 66h52v30h50v-14h44v46h46v32h36V186H70Z" fill="#DDEFEA"/>
<path d="M70 66h52v30h50v-14h44v46h46v32h36" fill="none" stroke="#0E6B66" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>
<circle cx="298" cy="160" r="10" fill="#FFC94A" stroke="#fff" stroke-width="4"/>
<g transform="translate(292 34) rotate(14)"><path d="M0 24 26 0h74a10 10 0 0 1 10 10v48a10 10 0 0 1-10 10H26L0 44Z" fill="#FFC94A"/><circle cx="22" cy="34" r="6" fill="#DDEFEA"/><path d="M60 16l12 16 12-16M72 32v22M60 36h24M60 45h24" fill="none" stroke="#1C1F23" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/></g>
<g><rect x="30" y="160" width="40" height="90" rx="10" fill="#8CC4EA"/><rect x="40" y="140" width="20" height="24" rx="4" fill="#6FB0DC"/><rect x="37" y="131" width="26" height="13" rx="4" fill="#2B5FB0"/><rect x="30" y="188" width="40" height="30" fill="#fff"/><path d="M50 193c5 7 8 10 8 14a8 8 0 0 1-16 0c0-4 3-7 8-14Z" fill="#2B5FB0"/></g>
<g><rect x="84" y="200" width="78" height="50" rx="8" fill="#2F3E50"/><rect x="92" y="208" width="40" height="22" rx="4" fill="#F1F4F7"/><path d="M98 219h26" stroke="#2B5FB0" stroke-width="4" stroke-linecap="round"/><g fill="#FFC94A"><rect x="94" y="238" width="7" height="12"/><rect x="105" y="238" width="7" height="12"/><rect x="116" y="238" width="7" height="12"/><rect x="127" y="238" width="7" height="12"/></g></g>
<g><path d="M318 178h60l10 18v46a8 8 0 0 1-8 8h-64a8 8 0 0 1-8-8v-46Z" fill="#E99A5B"/><path d="M308 196h80" stroke="#C9752F" stroke-width="3"/><path d="M338 178h20v30l-10-7-10 7Z" fill="#FBE3CD"/></g>
</svg>'''
MENU_ORDER = ["food", "sake", "home", "pet", "gadget", "kaden"]  # 「種類からさがす」とトップに並べる順
SAKE_NOTE = "お酒は20歳になってから。20歳未満の方の飲酒は法律で禁止されています。"
LEAD = "<!--lead-->"  # この場所に、選び方ガイドへのリンクと目次を入れる（site._with_guides・_with_toc）


def e(s) -> str:
    return html.escape(str(s), quote=True)


def genre(x: dict) -> str:
    """カテゴリ／カタログのジャンル（GENRES の ID）"""
    k = x.get("section") if x.get("group") == "daily" else x.get("group")
    return k if k in GENRES else "gadget" if x.get("group") == "gadget" else "home"


def icon(k: str) -> str:
    return (f'<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
            f'stroke-linejoin="round" aria-hidden="true">{GENRES[k]["svg"]}</svg>')


def badge(k: str) -> str:
    """見出しの左に置く、色つきの小さなアイコン"""
    return f'<span class="gi g-{k}">{icon(k)}</span>' if k in GENRES else ""


def tag(k: str, r: str = "", link: bool = True) -> str:
    """ジャンル名の札。link=True なら、そのジャンルの一覧へのリンク（r はルートへの相対パス）"""
    g = GENRES[k]
    inner = f'{icon(k)}{e(g["name"])}'
    return f'<a class="tag g-{k}" href="{r}{g["url"]}index.html">{inner}</a>' if link else f'<span class="tag g-{k}">{inner}</span>'


def big(url: str) -> str:
    """Yahoo!ショッピングの商品画像を、大きいサイズの URL にする（一覧用は 146px、大きいほうは 600px）"""
    return (url or "").replace("item-shopping.c.yimg.jp/i/g/", "item-shopping.c.yimg.jp/i/l/")


# サイズや使う場所で買う物が決まるカタログ。「いちばん安い 1 つ」ではなく、見出し（group）か商品（item）ごとの最安を並べる
BY_SIZE = {**dict.fromkeys(("alkaline", "drycell", "evolta", "impulse", "voltage", "petsheet", "deosheet", "mushuda", "kometouban",
                            "silcot-wet", "shaver-oil", "relief", "onpax"), "group"), "merries": "item"}


def answer_mode(cat: dict) -> str:
    """一覧ページの先頭に出すもの：one＝きょうの最安 1 つ、group・item＝サイズごとの最安、none＝出さない（型番の入力欄を先頭に）。
    カタログの "answer" で指定できる。本体の型番で買う物が決まる消耗品と互換品は none"""
    if cat.get("answer"):
        return cat["answer"]
    if cat.get("compat") or cat.get("compatible") or "kamipack" in cat["id"]:
        return "none"
    return BY_SIZE.get(cat["id"], "one")


def ship(x: dict) -> str:
    """送料の表示。ship（送料無料／条件付き送料無料／送料別）があればそれ、無ければ free から"""
    return x.get("ship") or ("送料無料" if x["free"] else "送料別")


def when(stamps: list[str]) -> str:
    """価格を取った日時を短く書く。["2026-12-11T15:17:57+09:00"] → "12/11 15:17 時点"。
    日時の違う出品が混ざるときは "12/10 9:05〜12/11 15:17 に取得"。読めないものは無視する"""
    ms = [m for m in (re.match(r"\d{4}-(\d\d)-(\d\d)[ T](\d\d:\d\d)", x or "") for x in sorted(x or "" for x in stamps)) if m]
    if not ms:
        return ""
    lo, hi = (f"{int(m[1])}/{int(m[2])} {m[3]}" for m in (ms[0], ms[-1]))
    return f"{hi} 時点" if lo == hi else f"{lo}〜{hi} に取得"


def sizes(xs: list[dict], per_label: str, asof: str = "", head: str = "サイズ・種類ごと", unit: str = "あたり") -> str:
    """サイズ・種類ごとのきょうの最安（answer と同じ中身の行を、順位を付けずに並べる）。asof（when() の文字）は価格を取った日時。
    1 台ずつ買う物では head を「型番ごと」、unit を「の価格」にする"""
    return (f'<p class="runh"><b>{e(head)}のきょうの最安</b><span class="muted small">{e(per_label)}{unit}{"・" + e(asof) if asof else ""}</span></p><div class="run">'
            + "".join(f'<a href="{e(x["href"])}">' + (f'<img src="{e(x["img"])}" alt="" width="64" height="64" loading="lazy" decoding="async">' if x["img"] else "")
                      + f'<span class="t"><span class="n">{e(x["name"])}</span><small>{e(x["total"])}・{ship(x)}</small></span><span class="p">{x["per"]}<small>円</small></span></a>' for x in xs)
            + '</div>')


def cheapest_line(x: dict, label: str, asof: str = "", note: str = "") -> str:
    """一覧ページの先頭の 1 行の結論（大きなカードを出さないページ用）。x は answer の main と同じ形。note は注意（型番で確かめる など）"""
    return (f'<p class="ans1"><b>{e(label)}</b>：<a href="{e(x["href"])}">{e(x["name"])}</a> <b>{x["per"]}円/{e(x["unit"])}</b>'
            f'（{e(x["total"])}・{shop_html(x["shop"])}・{ship(x)}）' + (' <span class="badge" title="取り寄せの出品。届くまで日数がかかる場合があります">取り寄せ</span>' if x.get("tori") else "")
            + (f'<span class="muted small">　{e(asof)}</span>' if asof else "")
            + (f'<br><span class="muted small">{e(note)}</span>' if note else "") + '</p>')


def hub_meta(items: int, ships: list[int], per_label: str) -> str:
    """一覧ページの見出しの下の 1 行：比べている商品数・出品数と、送料の扱い。
    ships は出品ごとの送料の区分（2＝送料無料・3＝条件付き送料無料・それ以外＝送料別。capsules.SHIP と同じ）"""
    if not ships:
        return ""
    n = {k: sum(1 for s in ships if (s if s in (2, 3) else 1) == k) for k in (2, 3, 1)}
    parts = "・".join(f"{lab} {n[k]:,}件" for k, lab in ((2, "送料無料"), (3, "条件付き送料無料"), (1, "送料別")) if n[k])
    return (f'<p class="muted small">{items:,}商品・{len(ships):,}件の出品を、{e(per_label)}あたりの価格で比べています。'
            f'価格に送料は含みません（{parts}）。</p>')


def short_labels(labels: list[str]) -> list[str]:
    """目次のボタンの文字。長い見出しは括弧の中を省く。省いて区別がつかなくなるときは、括弧の中の最初の語を残す"""
    base = [re.sub(r"（.*）$", "", x) for x in labels]
    out = []
    for x, b in zip(labels, base):
        c = x
        if len(x) > 18 and b != x and b:
            c = b if base.count(b) == 1 else f"{b}（{re.split(r'[：、（]', x[len(b) + 1:-1])[0]}）"
        out.append(c)
    return [x if out.count(c) > 1 else c for x, c in zip(labels, out)]


def spark(points: list[tuple[str, float]], label: str) -> str:
    """小さな推移の線。points は [(日付 YYYY-MM-DD, 値)]。2 日分たまるまでは出さない"""
    if len(points) < 2:
        return ""
    vs = [v for _, v in points]
    lo, hi = min(vs), max(vs)
    n = len(points) - 1
    xy = [(8 + 262 * i / n, 32 if hi == lo else 12 + 40 * (hi - v) / (hi - lo)) for i, v in enumerate(vs)]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in xy)
    d = [p[0][5:].replace("-", "/").lstrip("0") for p in (points[0], points[-1])]
    return (f'<div class="spark"><p>{e(label)}（{d[0]}〜{d[1]}）</p><svg viewBox="0 0 280 64" aria-hidden="true">'
            f'<polygon points="{line} 270,62 8,62"/><polyline points="{line}"/><circle cx="{xy[-1][0]:.1f}" cy="{xy[-1][1]:.1f}" r="6"/></svg></div>')


def answer(main: dict, subs: list[dict], spark_html: str = "", asof: str = "") -> str:
    """一覧ページの先頭の「きょうの最安」。main・subs は {img, name, href, per, unit, total, shop, free(送料込みか), url, lines}。
    asof（when() の文字）を渡すと、価格を取った日時を札の横に出す"""
    lines = "".join(f'<p class="free">{x}</p>' for x in main.get("lines", []))
    pic = f'<img src="{e(big(main["img"]))}" alt="" width="210" height="210" decoding="async">' if main["img"] else ""
    run = "".join(
        f'<a href="{e(x["href"])}"><span class="rk">{i}</span>'
        + (f'<img src="{e(x["img"])}" alt="" width="64" height="64" loading="lazy" decoding="async">' if x["img"] else "")
        + f'<span class="t"><span class="n">{e(x["name"])}</span><small>{e(x["total"])}・{ship(x)}</small></span><span class="p">{x["per"]}<small>円</small></span></a>'
        for i, x in enumerate(subs, 2))
    return (f'<section class="ans" aria-label="きょうの最安"><div class="ph">{pic}</div><div class="tx"><span class="lb">{e(main.get("label", "きょうの最安"))}</span>'
            + (f'<span class="asof">{e(asof)}</span>' if asof else "")
            + f'<p class="nm"><a href="{e(main["href"])}">{e(main["name"])}</a></p><div class="big">{main["per"]}<small>円/{e(main["unit"])}</small></div>'
            f'<p class="sub"><b>{e(main["total"])}</b>・{shop_html(main["shop"])}・{ship(main)}'
            + (' <span class="badge" title="取り寄せの出品。届くまで日数がかかる場合があります">取り寄せ</span>' if main.get("tori") else "")
            + f'</p>{lines}</div>'
            f'<div class="act"><a class="buy" href="{e(main["url"])}" target="_blank" rel="sponsored noopener">販売ページへ ›</a>{spark_html}</div></section>'
            + (f'<div class="run">{run}</div>' if run else ""))


def rotate(cands: list, n: int, today: str, key) -> list:
    """日替わりで n 個選ぶ。並びは ID から決まる固定の順で、毎日 n 個ずつ進む"""
    if not cands:
        return []
    xs = sorted(cands, key=lambda c: hashlib.sha1(key(c).encode()).hexdigest())
    i = date.fromisoformat(today).toordinal() * n
    return [xs[(i + j) % len(xs)] for j in range(min(n, len(xs)))]


def cards(xs: list[dict]) -> str:
    """トップの「きょうの最安」。xs は {genre, img, sub, name, href, per, unit, total}"""
    return '<div class="pg">' + "".join(
        f'<a class="pc" href="{e(x["href"])}"><span class="ph">{tag(x["genre"], link=False)}'
        f'<img src="{e(big(x["img"]))}" alt="" width="132" height="132" loading="lazy" decoding="async"></span>'
        f'<span class="bd"><small class="cn">{e(x["sub"])}</small><b class="nm">{e(x["name"])}</b>'
        f'<span class="up">{x["per"]}<small>円/{e(x["unit"])}</small></span><span class="tp">{e(x["total"])}</span></span></a>' for x in xs) + '</div>'


def picker(menu: list[dict], extra: dict) -> str:
    """トップの「なにをさがしますか？」。ジャンルを選ぶと、その種類が写真で並ぶ（最初は左端のジャンル）。extra は {ジャンル: 下に足す HTML}。
    JS が動かないときは、全部のジャンルを縦に並べ、ジャンルのボタンはその場所へのリンクになる"""
    if not menu:
        return ""
    first = menu[0]["id"]  # 左端のジャンル（いまは食品・飲料）を最初に開く（ユーザーの指示、2026-12-19）
    tabs = "".join(f'<a class="g-{m["id"]}{" on" if m["id"] == first else ""}" id="tab-{m["id"]}" href="#pick-{m["id"]}">{icon(m["id"])}<b>{e(m["name"])}</b></a>' for m in menu)
    panes = "".join(f'<div class="pane{" on" if m["id"] == first else ""}" id="pick-{m["id"]}"><h3{' class="hh"' if m.get("heads") else ""}>{e(m["name"])}</h3>{tiles(m, "")}{extra.get(m["id"], "")}</div>' for m in menu)
    return (f'<section class="pick" id="pick"><h2>なにをさがしますか？</h2><div class="tabs n{len(menu)}" aria-label="ジャンル">{tabs}</div>{panes}</section>{PICK_JS}')


# トップのジャンルの切り替え（タブ。左右の矢印キーでも動く）
PICK_JS = r"""<script>(function(){var p=document.getElementById("pick"),l=p.querySelector(".tabs"),t=[].slice.call(l.children);p.classList.add("js");l.setAttribute("role","tablist");
function sel(i,f){t.forEach(function(a,j){var o=i===j,q=document.getElementById(a.id.replace("tab-","pick-"));a.classList.toggle("on",o);q.classList.toggle("on",o);a.setAttribute("aria-selected",o);a.tabIndex=o?0:-1});if(f)t[i].focus()}
t.forEach(function(a,i){var q=document.getElementById(a.id.replace("tab-","pick-"));a.setAttribute("role","tab");a.setAttribute("aria-controls",q.id);q.setAttribute("role","tabpanel");q.setAttribute("aria-labelledby",a.id);
a.addEventListener("click",function(v){v.preventDefault();sel(i);if(l.getBoundingClientRect().top<=1)q.scrollIntoView()});
a.addEventListener("keydown",function(v){var k=v.key,n=t.length;if(k==="ArrowRight")sel((i+1)%n,1);else if(k==="ArrowLeft")sel((i+n-1)%n,1);else if(k===" "||k==="Enter")sel(i);else return;v.preventDefault()})});
var h=t.map(function(a){return a.hash}).indexOf(location.hash);sel(h<0?t.map(function(a){return a.className.indexOf(" on")>0}).indexOf(true):h)})();</script>"""


# 種類ごとのページの「形」のボタン（インスタント／スティック…）。選んだ形だけを出す。JS が動かないときは全部を縦に並べ、ボタンはその場所へのリンク
FORM_JS = r"""<script>(function(){var w=document.querySelector(".forms"),l=w.querySelector(".fchips"),t=[].slice.call(l.children);w.classList.add("js");l.setAttribute("role","tablist");
function q(a){return document.getElementById(a.hash.slice(1))}
function sel(i,f){t.forEach(function(a,j){var o=i===j;a.classList.toggle("on",o);q(a).classList.toggle("on",o);a.setAttribute("aria-selected",o);a.tabIndex=o?0:-1});if(f)t[i].focus()}
function go(i,f){sel(i,f);if(history.replaceState)history.replaceState(null,"",t[i].hash)}
t.forEach(function(a,i){a.setAttribute("role","tab");a.id="t"+a.hash.slice(1);a.setAttribute("aria-controls",a.hash.slice(1));q(a).setAttribute("role","tabpanel");q(a).setAttribute("aria-labelledby",a.id);
a.addEventListener("click",function(v){v.preventDefault();go(i)});
a.addEventListener("keydown",function(v){var k=v.key,n=t.length;if(k==="ArrowRight")go((i+1)%n,1);else if(k==="ArrowLeft")go((i+n-1)%n,1);else if(k===" "||k==="Enter")go(i);else return;v.preventDefault()})});
function h(){var i=t.map(function(a){return a.hash}).indexOf(location.hash);return i<0?0:i}sel(h());addEventListener("hashchange",function(){sel(h())})})();</script>"""


def _split(m: dict) -> list[tuple]:
    """ジャンルの種類を、heads の見出しごとに分ける。heads が無ければ見出しなしの 1 つ"""
    hs = m.get("heads") or [("", 0)]
    return [(h, m["items"][i:(hs[j + 1][1] if j + 1 < len(hs) else None)]) for j, (h, i) in enumerate(hs)]


def tiles(m: dict, pre: str) -> str:
    """1 つのジャンルの種類（写真＋短い名前）。m は {id, name, url, items: [(名前, URL, 写真)]}。pre はルートへの相対パス。
    heads（[(見出し, items の何番目からか)]）があれば、見出しごとに分ける（家電の「小物家電」「消耗品・交換部品」）"""
    def pic(u):
        return (f'<img src="{e(u)}" alt="" width="60" height="60" loading="lazy" decoding="async">' if u
                else '<span class="np" aria-hidden="true"></span>')
    return ((f'<p class="snote">{SAKE_NOTE}</p>' if m["id"] == "sake" else "")
            + "".join((f'<h3 class="kh">{e(h)}</h3>' if h else "") + '<ul class="kt">'
                      + "".join(f'<li><a href="{pre}{e(u)}">{pic(img)}<b>{e(n)}</b></a></li>' for n, u, img in xs) + '</ul>' for h, xs in _split(m))
            + f'<p class="kall"><a href="{pre}{m["url"]}index.html">{e(m["name"])}をすべて見る ›</a></p>')


# 「種類からさがす」（全ページのヘッダー）。中身は assets/menu.json から、開くときに読む。読めないときは /menu/ へ移る
MENU_JS = r"""(function(){
var b=document.querySelector(".mbtn");if(!b||!window.HTMLDialogElement||!window.fetch)return;
var root=new URL("../",b.href).href,D=null,d=null,busy=false;
function el(t,c,x){var n=document.createElement(t);if(c)n.className=c;if(x)n.textContent=x;return n}
function load(){return D?Promise.resolve(D):fetch(b.getAttribute("data-src")).then(function(r){if(!r.ok)throw 0;return r.json()}).then(function(x){return D=x})}
function link(n,u,img,c){var a=el("a",c);a.href=root+u;
if(img!==undefined){var p;if(img){p=el("img");p.src=img;p.alt="";p.width=p.height=46;p.loading="lazy"}else p=el("span","np");a.appendChild(p)}
a.appendChild(el("b","",n));return a}
function show(i){var g=D.genres[i],r=d.querySelector(".mr");r.textContent="";r.scrollTop=0;
[].forEach.call(d.querySelectorAll(".ml button"),function(x,j){x.setAttribute("aria-pressed",i===j)});
r.appendChild(el("h3","",g.name));if(g.note)r.appendChild(el("p","snote",g.note));
var l,H=g.heads||[["",0]];H.forEach(function(h,j){if(h[0])r.appendChild(el("h4","",h[0]));l=el("div","mk");g.items.slice(h[1],H[j+1]?H[j+1][1]:undefined).forEach(function(x){l.appendChild(link(x[0],x[1],x[2]))});r.appendChild(l)});
r.appendChild(link(g.name+"をすべて見る",g.url,undefined,"mall"));
r.appendChild(el("h3","mo","ほかの入口"));l=el("div","mx");D.links.forEach(function(x){l.appendChild(link(x[0],x[1]))});r.appendChild(l)}
function make(){d=el("dialog","menu");d.setAttribute("aria-labelledby","menut");
var h=el("div","mh"),t=el("h2","","種類からさがす"),x=el("button","mc","× 閉じる"),m=el("div","mb"),l=el("div","ml");
t.id="menut";x.type="button";x.onclick=function(){d.close()};h.appendChild(t);h.appendChild(x);
l.setAttribute("role","group");l.setAttribute("aria-label","ジャンル");
D.genres.forEach(function(g,i){var q=el("button","g-"+g.id);q.type="button";q.innerHTML=g.icon;q.appendChild(el("b","",g.name));q.onclick=function(){show(i)};l.appendChild(q)});
m.appendChild(l);m.appendChild(el("div","mr"));d.appendChild(h);d.appendChild(m);document.body.appendChild(d);
d.addEventListener("click",function(v){if(v.target===d)d.close()});
function un(){var s=document.documentElement;s.classList.remove("mopen");s.style.paddingRight="";b.setAttribute("aria-expanded","false")}
d.addEventListener("cancel",un);d.addEventListener("close",function(){un();b.focus()});
var here=[location.href].concat([].map.call(document.querySelectorAll(".crumb a"),function(a){return a.href})),n=-1,f=0;
D.genres.forEach(function(g,i){if(g.id==="home")f=i;if(here.some(function(u){return u.split("#")[0].indexOf(root+g.url)===0}))n=i});show(n<0?f:n)}
function open(){if(busy||d&&d.open)return;busy=true;load().then(function(){busy=false;if(!d)make();
var s=document.documentElement,w=innerWidth-s.clientWidth;s.classList.add("mopen");if(w>0)s.style.paddingRight=w+"px";
d.showModal();b.setAttribute("aria-expanded","true");var c=d.querySelector('.ml [aria-pressed="true"]');if(c)c.focus()}).catch(function(){location.href=b.href})}
b.setAttribute("role","button");b.setAttribute("aria-haspopup","dialog");b.setAttribute("aria-expanded","false");
b.addEventListener("click",function(v){if(v.ctrlKey||v.metaKey||v.shiftKey||v.button)return;v.preventDefault();open()});
b.addEventListener("keydown",function(v){if(v.key===" "){v.preventDefault();open()}});
})();
"""
MENU_VER = hashlib.sha1(MENU_JS.encode()).hexdigest()[:8]


CSS = "\n" + "".join(f'.g-{k}{{--gc:{g["c"]};--gb:{g["b"]}}}' for k, g in GENRES.items()) + """
.mark{width:34px;height:34px;flex:none;margin-right:10px}header .logo{display:inline-flex;align-items:center}.ic{width:24px;height:24px;display:block}
.gi{display:inline-grid;place-items:center;width:34px;height:34px;margin-right:10px;border-radius:10px;background:var(--gb);color:var(--gc);vertical-align:-3px}.gi .ic{width:21px;height:21px}
.tag{display:inline-flex;align-items:center;gap:4px;padding:2px 11px 2px 8px;border-radius:999px;background:var(--gb);color:var(--gc);font-size:.78rem;font-weight:700;line-height:1.8;text-decoration:none}.tag .ic{width:16px;height:16px}.tag+h1{margin-top:8px}a.tag{margin-top:10px}
.hero2{background:#DDEFEA;box-shadow:0 0 0 100vmax #DDEFEA;clip-path:inset(0 -100vmax);margin-top:4px}.hero2 .in{display:grid;grid-template-columns:minmax(0,1fr) 210px;gap:34px;align-items:center;padding:14px 0}
.hero2 h1{font-size:clamp(1.4rem,2.4vw,1.9rem);line-height:1.35;margin:0 0 .25em}.hero2 h1 span{display:inline-block}.hero2 p{margin:0}.hero2 .upd{margin:4px 0 0;font-size:.82rem;color:var(--sub)}.art{width:100%;height:auto;display:block}
a.pc:hover,.run a:hover{border-color:var(--acc)}
.sech{display:flex;align-items:baseline;justify-content:space-between;gap:12px;margin:34px 0 4px}.sech h2{margin:0;padding:0;border:0;font-size:1.4rem}.sech a{font-weight:700;font-size:.92rem;white-space:nowrap}.sech+.small{margin:0 0 12px}
.pg{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}a.pc{display:flex;flex-direction:column;background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden;text-decoration:none;color:var(--ink)}
.pc .ph{position:relative;display:grid;place-items:center;height:180px;background:#fff;border-bottom:1px solid var(--line)}.pc .ph img{width:132px;height:132px;object-fit:contain;margin-top:22px}.pc .tag{position:absolute;left:10px;top:9px}
.pc .bd{display:flex;flex-direction:column;flex:1;padding:12px 14px 14px}.pc .cn{color:var(--sub);font-size:.76rem;line-height:1.5;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:1;overflow:hidden}.pc .nm{font-size:.92rem;line-height:1.5;margin:0 0 8px;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;overflow-wrap:anywhere}
.up{margin-top:auto;color:var(--acc);font-weight:900;font-size:1.6rem;line-height:1.2}.up small{font-size:.82rem;font-weight:700;color:var(--ink)}.pc .tp{margin-top:2px;font-size:.82rem;color:var(--sub);line-height:1.5}
.ans{display:grid;grid-template-columns:210px minmax(0,1fr) 290px;gap:26px;align-items:center;padding:20px 24px;margin:14px 0 12px;background:var(--card);border:2px solid var(--acc);border-radius:18px}.ans .ph img{width:210px;height:210px;object-fit:contain;display:block}
.ans .lb{display:inline-block;background:var(--acc);color:#fff;font-weight:700;font-size:.86rem;border-radius:999px;padding:2px 14px}.ans p{margin:0}.ans .nm{font-size:1.12rem;font-weight:700;line-height:1.5;margin:8px 0 4px;overflow-wrap:anywhere}.ans .nm a{color:var(--ink);text-decoration:none}.ans .nm a:hover{text-decoration:underline}
.ans .big{font-weight:900;font-size:2.9rem;line-height:1.1;color:var(--acc)}.ans .big small{font-size:1rem;color:var(--ink);font-weight:700}.ans .sub{margin:6px 0 0;font-size:.95rem;line-height:1.6}.ans .free{margin:6px 0 0;font-size:.88rem;line-height:1.6;color:var(--sub)}
.ans .act .buy{display:flex;justify-content:center;align-items:center;min-height:52px;margin:0;font-size:1.02rem;border-radius:12px;background:var(--acc)}.ans .act .buy:hover{background:var(--acch)}.spark{margin-top:12px;border:1px solid var(--line);border-radius:12px;padding:8px 12px 6px}.spark p{font-size:.78rem;line-height:1.5;color:var(--sub)}.spark svg{width:100%;height:auto;display:block}.spark polygon{fill:#DDEFEA}.spark polyline{fill:none;stroke:var(--acc);stroke-width:3.5;stroke-linecap:round;stroke-linejoin:round}.spark circle{fill:#FFC94A;stroke:#fff;stroke-width:2}
.run{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:0 0 16px}.run a{display:flex;align-items:center;gap:12px;padding:10px 16px 10px 12px;background:var(--card);border:1px solid var(--line);border-radius:14px;text-decoration:none;color:var(--ink)}.run img{width:64px;height:64px;object-fit:contain;flex:none}
.run .rk{flex:none;width:26px;height:26px;border-radius:50%;display:grid;place-items:center;border:1px solid var(--iline);font-weight:700;font-size:.85rem}.run .t{flex:1;min-width:0;font-weight:700;font-size:.92rem;line-height:1.45;overflow-wrap:anywhere}.run .n{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;overflow:hidden}.run .t small{display:block;font-weight:400;color:var(--sub)}.run .p{font-weight:900;font-size:1.25rem;white-space:nowrap}.run .p small{font-size:.75rem}
.ans .asof{margin-left:8px;font-size:.8rem;color:var(--sub);white-space:nowrap}.ans .lb{max-width:100%}
.runh{display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 10px;margin:14px 0 8px}
.more{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:0 16px;margin:14px 0}.more summary{min-height:48px;display:flex;align-items:center;font-weight:700;cursor:pointer;list-style:none}.more summary::-webkit-details-marker{display:none}.more summary:after{content:"＋";margin-left:auto;color:var(--acc)}.more[open] summary:after{content:"－"}.more p{margin:0 0 14px}
@media(max-width:1000px){.ans{grid-template-columns:150px minmax(0,1fr)}.ans .ph img{width:150px;height:150px}.ans .act{grid-column:1/-1}}
@media(max-width:760px){.hero2 .in{display:block;padding:12px 0}.hero2 h1{font-size:1.12rem;margin:0}.hero2 p:not(.upd){display:none}.hero2 .upd{margin:2px 0 0}.hero2 .art{display:none}
.pg{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.pc .ph{height:146px}.pc .ph img{width:104px;height:104px}.pc .tag{left:7px;top:7px;font-size:.75rem}.pc .bd{padding:10px 11px 12px}.pc .nm{font-size:.86rem}.up{font-size:1.35rem}.sech h2{font-size:1.2rem}
.ans{display:block;padding:14px 16px 16px}.ans .ph{float:right;margin:36px -4px 4px 0;padding-left:10px;shape-outside:padding-box}.ans .ph img{width:108px;height:108px}.ans .nm{font-size:1rem}.ans .big{font-size:2.3rem}.ans .act{clear:both;padding-top:12px}.run{grid-template-columns:minmax(0,1fr);gap:8px}.run a{gap:10px;padding:10px 12px}.run img{width:52px;height:52px}.run .t{font-size:.88rem}.run .p{font-size:1.12rem}}
header .wrap{flex-wrap:nowrap;gap:16px;justify-content:flex-start}header .logo{flex:none;min-height:44px}
.mbtn{flex:none;display:inline-flex;align-items:center;gap:7px;min-height:46px;padding:0 18px;border-radius:12px;background:var(--acc);color:#fff;font-weight:700;font-size:.95rem;line-height:1.3;text-decoration:none;white-space:nowrap}.mbtn:hover{background:var(--acch);color:#fff}.mbtn svg{width:18px;height:18px;flex:none}
.hs{flex:1;min-width:0;display:flex;max-width:560px;margin-left:auto;border:1px solid var(--iline);border-radius:12px;overflow:hidden;background:var(--ibg)}.hs:focus-within{outline:3px solid var(--acc);outline-offset:2px}
.hs input{flex:1;min-width:0;min-height:44px;border:0;background:none;padding:0 14px;font:inherit;font-size:1rem;line-height:1.4;color:var(--ink);outline:0}.hs button{flex:none;min-height:44px;border:0;padding:0 18px;background:#DCEFEB;color:var(--acc);font:inherit;font-weight:700;font-size:.95rem;cursor:pointer}.hs button:hover{background:#c9e4de}
.mopen{overflow:hidden}.menu{width:min(960px,calc(100vw - 48px));max-width:none;height:min(720px,calc(100dvh - 48px));max-height:none;margin:auto;padding:0;border:0;border-radius:18px;overflow:hidden;background:var(--card);color:var(--ink)}.menu[open]{display:flex;flex-direction:column}.menu::backdrop{background:rgba(20,28,30,.55)}
.menu button{font:inherit;cursor:pointer}.mh{flex:none;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:8px 12px 8px 20px;border-bottom:1px solid var(--line)}.mh h2{margin:0;padding:0;border:0;font-size:1.1rem}.mh .mc{min-height:44px;padding:0 16px;border:1px solid var(--iline);border-radius:12px;background:var(--card);color:var(--ink);font-weight:700;font-size:.92rem}
.mb{flex:1;min-height:0;display:flex}.ml{flex:none;width:200px;overflow:auto;overscroll-behavior:contain;background:#E9E8E2}.ml button{display:flex;align-items:center;gap:12px;width:100%;min-height:60px;padding:10px 14px;border:0;border-bottom:1px solid #D9D7CF;border-left:4px solid transparent;background:none;color:var(--gc);text-align:left;font-size:.95rem;line-height:1.4}.ml button b{color:var(--ink)}.ml [aria-pressed=true]{background:var(--card);border-left-color:var(--gc)}.ml button:focus-visible{outline-offset:-4px}
.mr{flex:1;min-width:0;overflow:auto;overscroll-behavior:contain;padding:16px 24px 28px}.mr h3{margin:0 0 6px;font-size:1.1rem}.mr h4{margin:18px 0 2px;font-size:.95rem}.mr .mo{margin-top:28px}.mr a{display:flex;align-items:center;gap:12px;min-height:52px;padding:8px 2px;border-bottom:1px solid var(--line);color:var(--ink);text-decoration:none;font-size:.95rem;line-height:1.45}.mr a:hover b{color:var(--acc)}.mr a:after{content:"›";margin-left:auto;color:var(--acc);font-size:1.2rem}.mr a b{min-width:0;overflow-wrap:anywhere}.mr img,.mr .np{flex:none;width:46px;height:46px}.mr .mall b{color:var(--acc)}.mr a:focus-visible{outline-offset:-3px}
.mk,.mx{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:28px}.np{display:block;border-radius:10px;background:#EFEDE6}
.snote{margin:6px 0 12px;padding:10px 14px;background:#FBF0CC;border-radius:12px;color:var(--ink);font-size:.92rem;font-weight:700;line-height:1.6}
.kt{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(138px,1fr));gap:12px}.kt li{min-width:0;display:flex}.kt a{flex:1;min-width:0;display:flex;flex-direction:column;align-items:center;gap:8px;padding:14px 6px 12px;background:var(--card);border:1px solid var(--line);border-radius:14px;color:var(--ink);text-decoration:none;text-align:center;font-size:.9rem;line-height:1.4}.kt a:hover{border-color:var(--acc)}.kt img,.kt .np{width:72px;height:72px;object-fit:contain;flex:none}.kt b{max-width:100%;word-break:auto-phrase;overflow-wrap:anywhere}
.pick{margin:24px 0 8px}.pick h2{margin:0 0 14px;padding:0;border:0;font-size:1.4rem}.pick h3{margin:22px 0 10px;font-size:1.1rem}.pick.js .pane:not(.on),.pick.js .hh{display:none}.pick .mfind{margin-top:18px}
.tabs{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:10px}.tabs.n5{grid-template-columns:repeat(5,minmax(0,1fr))}.tabs a{display:flex;align-items:center;justify-content:center;gap:9px;min-height:60px;padding:8px 6px;background:var(--card);border:2px solid var(--line);border-radius:14px;color:var(--gc);text-decoration:none;font-size:.95rem;line-height:1.35}.tabs a:hover{border-color:var(--gc)}.tabs b{color:var(--ink)}.tabs .ic{flex:none}.pick.js .tabs .on{background:var(--gb);border-color:var(--gc)}.pick.js{display:contents}.pick.js>h2{margin-top:24px}.pick.js .tabs{position:sticky;top:0;z-index:5;background:var(--bg);padding:8px 0;margin:-8px 0 0}.pick.js .pane{scroll-margin-top:84px}
.kall{margin:10px 0 0}.kall a{display:inline-flex;align-items:center;min-height:44px;font-weight:700;font-size:.95rem}
.fchips{display:flex;flex-wrap:wrap;gap:8px;margin:18px 0 8px}.fchips a{margin:0;max-width:100%;white-space:normal;display:inline-flex;align-items:center;min-height:44px;padding:4px 18px;border:1px solid var(--iline);border-radius:999px;background:var(--card);color:var(--ink);font-weight:700;font-size:.92rem;line-height:1.4;text-decoration:none}.fchips a:hover{border-color:var(--acc)}.forms.js .fchips .on{background:var(--acc);border-color:var(--acc);color:#fff}.forms.js .pane:not(.on),.forms.js .pane>h2{display:none}.forms .pane{scroll-margin-top:12px}.forms .pane>h2{margin-top:22px}.forms .pane>h3{margin:28px 0 12px}
.fr .rk{font-size:.85rem}.run .t small{font-size:.78rem;line-height:1.5}.fr .sr{overflow-wrap:anywhere}.fmore{margin:0 0 22px}.fmore a{display:flex;align-items:center;justify-content:center;min-height:48px;padding:8px 16px;border:2px solid var(--acc);border-radius:12px;background:var(--card);color:var(--acc);font-weight:700;line-height:1.5;text-align:center;text-decoration:none}.fmore a:hover{background:var(--ibg)}
.mxs{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(min(260px,100%),1fr));gap:0 28px}.mxs a{display:flex;align-items:center;min-height:48px;border-bottom:1px solid var(--line);font-weight:700;text-decoration:none}
@media(max-width:900px){.tabs a{flex-direction:column;gap:3px}}
@media(max-width:760px){.pick{margin-top:18px}.pick h2{font-size:1.25rem;margin-bottom:12px}.pick h3{margin:16px 0 8px;font-size:1rem}.tabs,.tabs.n5{grid-template-columns:repeat(6,minmax(0,1fr));gap:8px}.tabs a{grid-column:span 2;font-size:.82rem;padding:8px 2px}.pick.js .tabs a{min-height:44px;padding:4px 2px}.pick.js .tabs .ic{display:none}.pick.js>h2{margin-top:18px}.pick.js .pane{scroll-margin-top:124px}.tabs.n5 a:nth-child(n+4){grid-column:span 3}
header .wrap{flex-wrap:wrap;gap:10px;padding:10px 16px 12px;justify-content:space-between}header .logo{font-size:1.06rem;letter-spacing:.02em}header .mark{width:32px;height:32px;margin-right:8px}.mbtn{min-height:44px;padding:0 12px;font-size:.875rem}.hs{flex:1 0 100%;max-width:none}
.menu{width:100vw;height:100dvh;margin:0;border-radius:0}.mh{padding-left:16px}.ml{width:112px}.ml button{flex-direction:column;justify-content:center;gap:3px;padding:10px 6px 10px 2px;text-align:center;font-size:.82rem}.mr{padding:12px 16px 28px}.mk,.mx{grid-template-columns:minmax(0,1fr)}
.kt{grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}.kt a{padding:9px 3px;gap:5px;border-radius:12px;font-size:.75rem;line-height:1.35}.kt img,.kt .np{width:56px;height:56px}}
@media(max-width:350px){header .mark{margin-right:5px;width:28px}header .logo{font-size:.95rem}.mbtn{padding:0 9px;font-size:.8rem}.kt{grid-template-columns:repeat(3,minmax(0,1fr))}.ml{width:96px}}
@media(max-width:350px){.hero2 h1{font-size:1rem}.run img{display:none}.sech{flex-wrap:wrap}}
/* リコール 1 件のページの表（見出しと文章の 2 列）：画面の幅に収めて折り返す（横にスライドさせない） */
.list.rdet{min-width:0;width:100%}.list.rdet td{overflow-wrap:anywhere}.list.rdet td a{min-width:0}
/* カタログのハブの比較表（capsules の table.list.hubt）：狭い画面では 1 商品を 1 枚のカードにし、値段の欄を 2 つずつ並べる（横スクロールで「まとめ買いの最安」が隠れないように） */
/* table に列ごとの見出し（--l1〜--l8。/ranking/ では <style> の class で付ける）があれば、その列の位置のマスはそれを使い、無ければ各マスの data-l を使う（/ranking/ を軽くする。site._hoist_labels） */
@media(max-width:600px){.list.hubt{min-width:0;width:100%}.list.hubt thead{display:none}.list.hubt tr{display:flex;flex-wrap:wrap;border-bottom:1px solid var(--line)}.list.hubt tr:last-child{border-bottom:0}.list.hubt td{display:block;border-bottom:0;min-width:0;box-sizing:border-box}.list.hubt td.rank{flex:0 0 2.4em;display:flex;align-items:center;justify-content:center}.list.hubt td.thumb{flex:0 0 60px}.list.hubt td.nm{flex:1 0 calc(100% - 2.4em - 60px)}.list.hubt td a{min-width:0}.list.hubt td.num{flex:0 0 50%;text-align:left;padding:6px 10px;white-space:normal;overflow-wrap:anywhere}.list.hubt td.num:last-child:nth-child(even){flex-basis:100%}.list.hubt td.num::before{content:attr(data-l);display:block;font-size:11px;font-weight:700;color:var(--sub)}.list.hubt td.num:nth-child(1)::before{content:var(--l1,attr(data-l))}.list.hubt td.num:nth-child(2)::before{content:var(--l2,attr(data-l))}.list.hubt td.num:nth-child(3)::before{content:var(--l3,attr(data-l))}.list.hubt td.num:nth-child(4)::before{content:var(--l4,attr(data-l))}.list.hubt td.num:nth-child(5)::before{content:var(--l5,attr(data-l))}.list.hubt td.num:nth-child(6)::before{content:var(--l6,attr(data-l))}.list.hubt td.num:nth-child(7)::before{content:var(--l7,attr(data-l))}.list.hubt td.num:nth-child(8)::before{content:var(--l8,attr(data-l))}}
/* スマホでは「見る」「販売ページへ」の小さなボタンを、指で押しやすい高さにする（25px → 36px）。出品名の長い英数字のつながりは折り返して、表が横にはみ出さないようにする */
@media(max-width:600px){a.buy.sm,.list td a.buy.sm{min-height:36px;box-sizing:border-box;padding:8px 10px}.list.allo td.thumb+td{overflow-wrap:anywhere}}
/* 説明文の中の仕様の表（capsules._spec_table）：狭い画面では 1 商品を 1 枚のカードにし、型番の下に仕様を 2 つずつ並べる（横スクロールで型番と仕様の対応が見えなくならないように） */
@media(max-width:600px){.list.sptb{min-width:0;width:100%}.list.sptb thead{display:none}.list.sptb tbody{display:block}.list.sptb tr{display:flex;flex-wrap:wrap;padding:8px 0;border-bottom:1px solid var(--line)}.list.sptb tr:last-child{border-bottom:0}.list.sptb td{display:block;flex:0 0 50%;box-sizing:border-box;border:0;padding:3px 10px;line-height:1.5;overflow-wrap:anywhere}.list.sptb td:first-child{flex-basis:100%;font-size:1rem;font-weight:700}.list.sptb td:last-child:nth-child(even){flex-basis:100%}.list.sptb td::before{content:attr(data-l);display:block;font-size:11px;font-weight:700;color:var(--sub)}.list.sptb td:first-child::before{display:inline-block;margin-right:8px}.list.sptb td a{display:inline-block;min-width:0;padding:4px 0}}
/* スマホでは、パンくずと「（シリーズ名）をすべて比べる」を指で押しやすい高さにする（パンくず 21px → 31px、「すべて比べる」19px → 44px）。パンくずは上下の余白を減らして行の間を広げ、折り返しが 3〜4 行でも下の「今日の答え」がほとんど下がらないようにする。行の高さは 32px（29px では、折り返した行やすぐ上の要素に a の上下の余白が隠れ、「家電」などの押せる高さが 29px になっていた）。a は inline のままにする（inline-block にすると長い名前が次の行へ送られて、行が増える） */
@media(max-width:600px){.crumb{margin:3px 0;line-height:32px}.crumb a{padding:5px 0}.sibs+.small{margin:2px 0}.sibs+.small a{display:inline-flex;align-items:center;min-height:44px}}
/* スマホでは、フッターのリンクと、型番ごとのページ（/kaden/model/）の表の下のリンク・ほかの型番を指で押しやすい高さにする（19px → 32px） */
@media(max-width:600px){footer a,.tablewrap.ans1~.small a,.tablewrap.ans1~.guidelist a{display:inline-flex;align-items:center;min-height:32px}.tablewrap.ans1~details.small summary{padding:6px 0}}
/* 375px 幅で 64 ページを測って直したもの（2026-12-22）：指で押す所を 32px 以上に（Amazon の小ボタン 29px・表の商品名 25px・ガイドの目次 21px・関連ガイド 24px・リコールの「詳細」23px・ジャンル札 26px・フッターの 2 字のリンクの幅 26px・中分類見出しのリンク 25px・リコールの「このリコールのページ」19px・パンくず 31px など。文中のリンクは除く）、12px 未満の文字（まとめ買いの札 11.5px など）を 12px に */
.bundle{font-size:.75rem}.guide .bar em small{font-size:12px}
@media(max-width:600px){.list td a.amzmini,a.amzmini{display:inline-flex;align-items:center;min-height:32px;padding-top:0;padding-bottom:0}.list td>a:not(.amzmini),.ans .nm a{display:inline-block;padding:4px 0}.guide .toc li a{display:inline-block;padding:3px 0}.guidelist a{display:inline-block;padding:4px 0}.deal details>summary.small{padding:5px 0}.mfind .small a{display:inline-block;padding:5px 0}h2>a,h3.subh>a{display:inline-block;padding:4px 0;min-height:32px}.deal>a{display:inline-block;padding:5px 0}.wrap>a.tag{padding-top:5px;padding-bottom:5px}.fnav a{min-width:32px;justify-content:center}.crumb a{padding:6px 0}.summary p select,.summary p input{min-height:36px}}
/* 375px 幅で 98 ページを測って直したもの（2026-12-22 23 時）：ネットスーパーの一覧のカードの商品名 24px・シリーズへのリンク 19px、トップの「ランキングを見る」26px・「選び方ガイドをすべて見る」19px、カタログの説明の下の 1 行だけの太字リンク（「品番から探す（対応表）」など）24px を 32px 以上に。型番ごとのページの「ほかの型番」の短い型番（幅 31px）は幅も 32px 以上に */
@media(max-width:600px){.cmain>h3>a,.cmain>p.muted>a:only-child{display:inline-block;padding:4px 0;min-height:32px;box-sizing:border-box}.cmain>p.muted>a:only-child{padding:7px 0}.sech>a{display:inline-flex;align-items:center;min-height:32px}.zone>p.small>a:only-child{display:inline-block;padding:7px 0}p>b:only-child>a:only-child{display:inline-block;padding:4px 0}.tablewrap.ans1~details.small p a{min-width:32px;justify-content:center}}
/* まだ測っていなかった 89 ページ（リコール詳細・メーカー別・ガイド記事・型番ごと・週次まとめ・/about/ など）を 375px と PC 幅で測って直したもの（2026-12-23）：
   メーカー別のページの目次（.ftoc）の長い項目が「nav a{white-space:nowrap}」で折り返さず、横に最大 166px はみ出していた（5 ページ）。/about/ の表の見出しのリンク（高さ 21px・2 字の幅 29px）を 32px 以上に。
   週次まとめなどの PC 用の推移の図（幅 680 の図）の軸の数字 11px を 12px に（601〜760px では図が縮むので 15px） */
.ftoc .tl,.ftoc summary{white-space:normal;overflow-wrap:anywhere}.diagram .chart-pc .ax{font-size:12px}
@media(max-width:760px){.diagram .chart-pc .ax{font-size:15px}}
@media(max-width:600px){th>a:only-child{display:inline-block;padding:6px 0;min-width:32px}}
/* 型番ごとのページの「同じ消耗品を使う、ほかの型番」の開閉の中の見出し（models.grouped）。
   スマホでは上の「.tablewrap.ans1~.small a{min-height:32px}」が開閉の中の丸いボタン（.subtoc a の 40px）を 32px に縮めていたので、ほかのページの目次と同じ 40px に戻す（.subtoc そのものは変えない） */
.ohd,.ohd2{margin:14px 0 0;font-weight:700;color:var(--ink)}.ohd{font-size:.95rem;padding-top:10px;border-top:1px solid var(--line)}.ohd+.ohd2,.ohd+.subtoc,.ohd2+.subtoc{margin-top:6px}
@media(max-width:600px){.tablewrap.ans1~details.small .subtoc a{min-height:40px}}
/* 375px 幅で新しいページ（新カタログ 10・ガイド 4・/maker/ 34・/use/ 13）と無作為の 30 ページを測って直したもの（2026-12-23 朝）：
   メーカー別のページの「選び方ガイド」の並び（h2#guides の下の .sibs）のリンクが高さ 23px（14 ページ・40 か所）だったので 32px 以上に */
@media(max-width:600px){#guides+.sibs a{display:inline-block;padding:5px 0}}
/* 加湿空気清浄機などの仕様の表（.list.sptb）の「使える消耗品」のリンク（29px。/panasonic-kashitsu/・/sharp-kashitsu/ で 14 か所）を 32px 以上に */
@media(max-width:600px){.list.sptb td a{padding:6px 0}}
/* 一覧ページのリコールの枠の出典（.recall .src、site.py で 11px）を 12px に */
.recall .src{font-size:12px}
/* 新しいページ（/whisper/・/sharp-kashitsu/・/ginspoon-mitsuboshi/・ガイド 3 本・/maker/・/tiger-kettle/）と無作為 20 ページを 375px と PC 幅で測って直したもの（2026-12-23 08 時）：
   一覧のリコールの枠を開いたときの商品名のリンク（inline のまま 20px）と、ガイド記事の表の 1 語だけのリンク（/guide/bath-guide/ の「バブ」高さ 21px・幅 29px）を 32px 以上に。ガイド記事の表の商品名は語の途中で折り返さない（「バス／クリ／ン」と 3 行になっていた。表は 375px に収まる）。
   リコールの商品名は inline のまま上下の余白で広げる（inline-block にすると長い名前が次の行へ送られる）。行の間も広げて、隣の行の押す所と重ならないようにする */
@media(max-width:600px){.rclist li{line-height:1.9}.rclist li>a{padding:6px 0}.guide td>a{word-break:keep-all;overflow-wrap:break-word}.guide td>a:only-child{display:inline-block;padding:6px 0;min-width:32px}}
/* PC 幅でも指で操作する画面（タブレットなど。pointer:coarse）では、スマホと同じく表の小さなボタン・商品名を押しやすい高さにする（マウスの PC は今の見た目のまま） */
/* 375px 幅で /maker/・/recall/・/use/・/guide/・*-hikaku・/about/・/search/ の 73 ページを測って直したもの（2026-12-23 昼）：
   メーカー別のページの「ほかのメーカーと比べる」（h2#cross の下の .sibs）のリンク 24px（測った 10 ページで 55 か所、同じ欄は全 20 ページ）と、リコールの一覧の「ほかの種類（あと N）」の開閉 23px を 32px 以上に */
@media(max-width:600px){#cross+.sibs a{display:inline-block;padding:5px 0}.wrap>details.small>summary{padding:5px 0}}
@media(min-width:601px) and (pointer:coarse){a.buy.sm,.list td a.buy.sm{min-height:36px;box-sizing:border-box;padding:8px 10px}.list td a.amzmini,a.amzmini{display:inline-flex;align-items:center;min-height:32px;padding-top:0;padding-bottom:0}.list td>a:not(.amzmini),.cmain>h3>a{display:inline-block;padding:4px 0;min-height:32px;box-sizing:border-box}.rclist li{line-height:1.9}.rclist li>a{padding:6px 0}.guide td>a:only-child{display:inline-block;padding:6px 0;min-width:32px}}
/* 375px 幅で 41 ページを測って直したもの（2026-12-23 09 時）：小さな灰色の注記のリンク（「価格の取り方」・リコールの出典 URL など）19px と、/recall/ の「ほかの種類（あと N）」23px を 32px 以上に */
@media(max-width:600px){p.muted.small a{display:inline-block;padding:6px 0;max-width:100%;overflow-wrap:anywhere}main>details.small>summary{padding:5px 0}}
/* 最近足したカタログ（/whisper/・/rikenwrap/・/pigeon-wipe/・/nepia-toilet/・/mondahmin-○○/・/dainichi-kashitsu/・/silcot-○○/・/eneloop/ など）の一覧と商品ページ 32 ページを 375px と PC 幅で測って直したもの（2026-12-23 夜）：
   仕様の表（.list.sptb）の型番・「使える消耗品」のリンクが、商品名用の「.list td a{min-width:240px}」で 1 列 252px に広がり、PC 幅でも表が横スクロールになっていた（/dainichi-kashitsu/ 19px・/sharp-kashitsu/ 275px）ので、この表だけ最小幅を外す。
   スマホでは、まとめの枠・冒頭の文の中のリンク（高さ 24px）、リコールの注記の「公式の案内」（19px）、Amazon をサイズで探すリンク（19px）を 32px 以上に（文の中のリンクは inline のまま上下の余白で広げ、見た目と折り返しは変えない） */
.list.sptb td a{min-width:0}
@media(max-width:600px){.summary li>a:not([class]),main.wrap>p:not([class])>a:not([class]){padding:4px 0}.recall .note>a:not([class]){padding:7px 0}.amzcta p.small a{display:inline-block;padding:6px 0}}
/* 続けて新しいカタログ 50 ページを 375px で測ったもの：型番の新旧の比較の文（一覧の section.ser と商品ページの冒頭の段落、/nanocare-iron/・/panasonic-kashitsu/）の型番リンク（24px）と「出典（メーカー公式）」（19px）も同じく上下の余白で 32px 以上に */
@media(max-width:600px){section.ser>p>a:not([class]){padding:4px 0}section.ser>p>span.small>a:not([class]),main.wrap>p:not([class])>span.small>a:not([class]){padding:7px 0}}
/* リコールの一覧・1 件のページの写真と、一覧の「詳細」の開閉（details.rd。中の小さい字も）・回り込みの解除。以前は各所に style で書いていたのを class にした（見た目は同じ。一覧のページを約 15KB 軽くする。BACKLOG 0seo） */
img.rim{object-fit:contain;background:#fff;border:1px solid var(--line);border-radius:8px}img.rim.rf{float:right;margin:0 0 8px 12px}.deal details.rd>summary{font-size:.8rem;padding:7px 0}.rd p>b,.rd p>span,.rd p>a{font-size:.8rem}.clr{clear:both}
/* /recall/ の区分のカード・新着の区分へのリンク（以前は style で書いていた） */
.cards.rcards{grid-template-columns:repeat(auto-fit,minmax(min(240px,calc(50% - 6px)),1fr))}.rcards h3{word-break:keep-all}a.r7{display:inline-block;padding:7px 0}
"""
