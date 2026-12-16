"""見た目の部品（2026-12-16 のデザイン）：ロゴ、ジャンルの色とアイコン、トップの絵、「きょうの最安」のカード。

- ジャンルは 5 つ（GENRES）。大分類 daily は中分類（食品・飲料／日用品／ペット）で分ける
- 一覧ページの先頭の大きなカード（answer）は、そのページの商品どうしが「どれを買ってもよい」ときだけ出す（answer_mode）。
  本体の型番で買う物が決まる消耗品は、最安の 1 つを大きく出すと別の機種用を買うおそれがあるので、型番の入力欄を先頭にする
- 「おすすめ」「人気」とは書かない。価格は取得できた出品の中での単位あたりの最安
"""
from __future__ import annotations

import hashlib
import html
import re
from datetime import date

GENRES = {
    "gadget": {"name": "ガジェット", "c": "#2B5FB0", "b": "#E5EDF9", "url": "gadget/", "ex": "SSD・充電器など",
              "svg": '<path d="M7 3h7l4 4.500V19a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"/><path d="M8.500 6.500v3M11.500 6.500v3M14.500 7.500v2M8.500 16.500h6"/>'},
    "food": {"name": "食品・飲料", "c": "#B9560F", "b": "#FCEBDB", "url": "daily/food/", "ex": "水・コーヒーなど",
            "svg": '<path d="M9 3h6M10 3v3.5L7.5 10v9.5A1.5 1.5 0 0 0 9 21h6a1.5 1.5 0 0 0 1.5-1.5V10L14 6.5V3M7.5 13h9"/>'},
    "home": {"name": "日用品", "c": "#0E6B66", "b": "#DCEFEB", "url": "daily/home/", "ex": "洗剤・紙製品など",
            "svg": '<path d="M8 9h8l1.5 3v7.5A1.5 1.5 0 0 1 16 21H8a1.5 1.5 0 0 1-1.5-1.5V12L8 9ZM10 9V5.5h4.5L17 7M10 3h4"/>'},
    "pet": {"name": "ペット", "c": "#A23C66", "b": "#F9E4EC", "url": "daily/pet/", "ex": "おやつ・猫砂など",
           "svg": '<g fill="currentColor" stroke="none"><circle cx="5" cy="11" r="2.1"/><circle cx="19" cy="11" r="2.1"/><circle cx="9" cy="6" r="2.1"/><circle cx="15" cy="6" r="2.1"/></g><path d="M12 11.5c-2.6 0-5 2.8-5 5.2 0 1.6 1.3 2.6 2.8 2.3 1.500-.3 2.900-.3 4.400 0 1.500.3 2.800-.7 2.800-2.300 0-2.400-2.400-5.200-5-5.200Z"/>'},
    "kaden": {"name": "家電の消耗品", "c": "#5F4AA6", "b": "#ECE8F8", "url": "kaden/", "ex": "インク・替刃など",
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


def sizes(xs: list[dict], per_label: str) -> str:
    """サイズ・種類ごとのきょうの最安（answer と同じ中身の行を、順位を付けずに並べる）"""
    return (f'<p class="runh"><b>サイズ・種類ごとのきょうの最安</b><span class="muted small">{e(per_label)}あたり</span></p><div class="run">'
            + "".join(f'<a href="{e(x["href"])}">' + (f'<img src="{e(x["img"])}" alt="" width="64" height="64" loading="lazy" decoding="async">' if x["img"] else "")
                      + f'<span class="t"><span class="n">{e(x["name"])}</span><small>{e(x["total"])}・{"送料無料" if x["free"] else "送料別"}</small></span><span class="p">{x["per"]}<small>円</small></span></a>' for x in xs)
            + '</div>')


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


def answer(main: dict, subs: list[dict], spark_html: str = "") -> str:
    """一覧ページの先頭の「きょうの最安」。main・subs は {img, name, href, per, unit, total, shop, free(送料込みか), url, lines}"""
    def ship(x):
        return "送料無料" if x["free"] else "送料別"
    lines = "".join(f'<p class="free">{x}</p>' for x in main.get("lines", []))
    pic = f'<img src="{e(big(main["img"]))}" alt="" width="210" height="210" decoding="async">' if main["img"] else ""
    run = "".join(
        f'<a href="{e(x["href"])}"><span class="rk">{i}</span>'
        + (f'<img src="{e(x["img"])}" alt="" width="64" height="64" loading="lazy" decoding="async">' if x["img"] else "")
        + f'<span class="t"><span class="n">{e(x["name"])}</span><small>{e(x["total"])}・{ship(x)}</small></span><span class="p">{x["per"]}<small>円</small></span></a>'
        for i, x in enumerate(subs, 2))
    return (f'<section class="ans" aria-label="きょうの最安"><div class="ph">{pic}</div><div class="tx"><span class="lb">{e(main.get("label", "きょうの最安"))}</span>'
            f'<p class="nm"><a href="{e(main["href"])}">{e(main["name"])}</a></p><div class="big">{main["per"]}<small>円/{e(main["unit"])}</small></div>'
            f'<p class="sub"><b>{e(main["total"])}</b>・{e(main["shop"])}・{ship(main)}</p>{lines}</div>'
            f'<div class="act"><a class="buy" href="{e(main["url"])}" target="_blank" rel="sponsored noopener">販売ページへ ›</a>{spark_html}</div></section>'
            + (f'<div class="run">{run}</div>' if run else ""))


def fold(intro: str, first: bool) -> str:
    """一覧ページの説明文（HTML）。長いものはたたむ。first=True なら最初の 1 文は見せておく"""
    if len(re.sub(r"<[^>]+>", "", intro)) <= 70:
        return f"<p>{intro}</p>"
    m = re.match(r"(?:[^。<]|<b>|</b>)+。", intro) if first else None
    return ((f"<p>{m.group(0)}</p>" if m and m.group(0).count("<b>") == m.group(0).count("</b>") else "")
            + f'<details class="more"><summary>このページで比べている商品の説明</summary><p>{intro}</p></details>')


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


def genre_nav(ids) -> str:
    return ('<nav class="gnav" aria-label="ジャンルから選ぶ">' + "".join(
        f'<a href="{GENRES[k]["url"]}index.html"><span class="ci g-{k}">{icon(k)}</span><span><b>{e(GENRES[k]["name"])}</b>'
        f'<small>{e(GENRES[k]["ex"])}</small></span></a>' for k in ids) + '</nav>')


CSS = "\n" + "".join(f'.g-{k}{{--gc:{g["c"]};--gb:{g["b"]}}}' for k, g in GENRES.items()) + """
.mark{width:34px;height:34px;flex:none;margin-right:10px}header .logo{display:inline-flex;align-items:center}.ic{width:24px;height:24px;display:block}
.gi{display:inline-grid;place-items:center;width:34px;height:34px;margin-right:10px;border-radius:10px;background:var(--gb);color:var(--gc);vertical-align:-3px}.gi .ic{width:21px;height:21px}
.tag{display:inline-flex;align-items:center;gap:4px;padding:2px 11px 2px 8px;border-radius:999px;background:var(--gb);color:var(--gc);font-size:.78rem;font-weight:700;line-height:1.8;text-decoration:none}.tag .ic{width:16px;height:16px}.tag+h1{margin-top:8px}a.tag{margin-top:10px}
.hero2{background:#DDEFEA;box-shadow:0 0 0 100vmax #DDEFEA;clip-path:inset(0 -100vmax);margin-top:4px}.hero2 .in{display:grid;grid-template-columns:minmax(0,1fr) 430px;gap:34px;align-items:center;padding:36px 0 32px}
.hero2 h1{font-size:2.45rem;line-height:1.35;margin:0 0 .35em}.hero2 h1 span{display:inline-block}.hero2 p{margin:0 0 18px}.hero2 .sbox{margin:0;max-width:520px}.hero2 .sbox input{background:#fff}.hero2 .upd{margin:12px 0 0;font-size:.82rem;color:var(--sub)}.art{width:100%;height:auto;display:block}
.gnav{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;margin:22px 0 8px}.gnav a{margin:0;display:flex;align-items:center;gap:12px;padding:12px 14px;background:var(--card);border:1px solid var(--line);border-radius:14px;text-decoration:none;color:var(--ink);white-space:normal}.gnav a:hover,.pc:hover,.run a:hover{border-color:var(--acc)}
.gnav .ci{flex:none;display:grid;place-items:center;width:46px;height:46px;border-radius:12px;background:var(--gb);color:var(--gc)}.gnav .ci .ic{width:27px;height:27px}.gnav span{min-width:0}.gnav b{display:block;line-height:1.35;font-size:.98rem}.gnav small{display:block;color:var(--sub);font-size:.76rem;line-height:1.4}
.sech{display:flex;align-items:baseline;justify-content:space-between;gap:12px;margin:34px 0 4px}.sech h2{margin:0;padding:0;border:0;font-size:1.4rem}.sech a{font-weight:700;font-size:.92rem;white-space:nowrap}.sech+.small{margin:0 0 12px}
.pg{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}.pc{display:flex;flex-direction:column;background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden;text-decoration:none;color:var(--ink)}
.pc .ph{position:relative;display:grid;place-items:center;height:180px;background:#fff;border-bottom:1px solid var(--line)}.pc .ph img{width:132px;height:132px;object-fit:contain;margin-top:22px}.pc .tag{position:absolute;left:10px;top:9px}
.pc .bd{display:flex;flex-direction:column;flex:1;padding:12px 14px 14px}.pc .cn{color:var(--sub);font-size:.76rem;line-height:1.5;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:1;overflow:hidden}.pc .nm{font-size:.92rem;line-height:1.5;margin:0 0 8px;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;overflow-wrap:anywhere}
.up{margin-top:auto;color:var(--acc);font-weight:900;font-size:1.6rem;line-height:1.2}.up small{font-size:.82rem;font-weight:700;color:var(--ink)}.pc .tp{margin-top:2px;font-size:.82rem;color:var(--sub);line-height:1.5}
.ans{display:grid;grid-template-columns:210px minmax(0,1fr) 290px;gap:26px;align-items:center;padding:20px 24px;margin:14px 0 12px;background:var(--card);border:2px solid var(--acc);border-radius:18px}.ans .ph img{width:210px;height:210px;object-fit:contain;display:block}
.ans .lb{display:inline-block;background:var(--acc);color:#fff;font-weight:700;font-size:.86rem;border-radius:999px;padding:2px 14px}.ans p{margin:0}.ans .nm{font-size:1.12rem;font-weight:700;line-height:1.5;margin:8px 0 4px;overflow-wrap:anywhere}.ans .nm a{color:var(--ink);text-decoration:none}.ans .nm a:hover{text-decoration:underline}
.ans .big{font-weight:900;font-size:2.9rem;line-height:1.1;color:var(--acc)}.ans .big small{font-size:1rem;color:var(--ink);font-weight:700}.ans .sub{margin:6px 0 0;font-size:.95rem;line-height:1.6}.ans .free{margin:6px 0 0;font-size:.88rem;line-height:1.6;color:var(--sub)}
.ans .act .buy{display:flex;justify-content:center;align-items:center;min-height:52px;margin:0;font-size:1.02rem;border-radius:12px;background:var(--acc)}.ans .act .buy:hover{background:var(--acch)}.spark{margin-top:12px;border:1px solid var(--line);border-radius:12px;padding:8px 12px 6px}.spark p{font-size:.78rem;line-height:1.5;color:var(--sub)}.spark svg{width:100%;height:auto;display:block}.spark polygon{fill:#DDEFEA}.spark polyline{fill:none;stroke:var(--acc);stroke-width:3.5;stroke-linecap:round;stroke-linejoin:round}.spark circle{fill:#FFC94A;stroke:#fff;stroke-width:2}
.run{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:0 0 16px}.run a{display:flex;align-items:center;gap:12px;padding:10px 16px 10px 12px;background:var(--card);border:1px solid var(--line);border-radius:14px;text-decoration:none;color:var(--ink)}.run img{width:64px;height:64px;object-fit:contain;flex:none}
.run .rk{flex:none;width:26px;height:26px;border-radius:50%;display:grid;place-items:center;border:1px solid var(--iline);font-weight:700;font-size:.85rem}.run .t{flex:1;min-width:0;font-weight:700;font-size:.92rem;line-height:1.45;overflow-wrap:anywhere}.run .n{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;overflow:hidden}.run .t small{display:block;font-weight:400;color:var(--sub)}.run .p{font-weight:900;font-size:1.25rem;white-space:nowrap}.run .p small{font-size:.75rem}
.runh{display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 10px;margin:14px 0 8px}
.more{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:0 16px;margin:14px 0}.more summary{min-height:48px;display:flex;align-items:center;font-weight:700;cursor:pointer;list-style:none}.more summary::-webkit-details-marker{display:none}.more summary:after{content:"＋";margin-left:auto;color:var(--acc)}.more[open] summary:after{content:"－"}.more p{margin:0 0 14px}
@media(max-width:1000px){.hero2 .in{grid-template-columns:minmax(0,1fr) 300px}.hero2 h1{font-size:1.9rem}.gnav{grid-template-columns:repeat(3,minmax(0,1fr))}.ans{grid-template-columns:150px minmax(0,1fr)}.ans .ph img{width:150px;height:150px}.ans .act{grid-column:1/-1}}
@media(max-width:760px){.hero2 .in{display:block;padding:22px 0 14px}.hero2 h1{font-size:clamp(1.28rem,6.2vw,1.5rem)}.hero2 p{font-size:.95rem;margin-bottom:14px}.hero2 .art{width:210px;margin:0 auto}
.gnav{grid-template-columns:repeat(6,minmax(0,1fr));gap:10px}.gnav a{grid-column:span 2;flex-direction:column;gap:6px;padding:12px 4px;text-align:center}.gnav a:nth-child(n+4){grid-column:span 3}.gnav b{font-size:.86rem}.gnav small{font-size:.7rem}
.pg{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.pc .ph{height:146px}.pc .ph img{width:104px;height:104px}.pc .tag{left:7px;top:7px;font-size:.72rem}.pc .bd{padding:10px 11px 12px}.pc .nm{font-size:.86rem}.up{font-size:1.35rem}.sech h2{font-size:1.2rem}
.ans{display:block;padding:14px 16px 16px}.ans .ph{float:right;margin:30px -4px 4px 10px}.ans .ph img{width:108px;height:108px}.ans .nm{font-size:1rem}.ans .big{font-size:2.3rem}.ans .act{clear:both;padding-top:12px}.run{grid-template-columns:minmax(0,1fr);gap:8px}.run a{gap:10px;padding:10px 12px}.run img{width:52px;height:52px}.run .t{font-size:.88rem}.run .p{font-size:1.12rem}}
@media(max-width:350px){.hero2 h1{font-size:1.28rem}.run img{display:none}.gnav b{font-size:.78rem}.sech{flex-wrap:wrap}}
"""
