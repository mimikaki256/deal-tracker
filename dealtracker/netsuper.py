"""ネットスーパー・まとめて届く店で買えるもののページ（/netsuper/、BACKLOG 0j）

config の bundle_shops の店の今日の出品を、カタログの見出し（groups）ごとに 1 行で並べ、その店での最安の単価と、
同じ商品のサイト全体の最安の単価を比べる。見出しをまたいで単価を混ぜない（種類や大きさが違うため）。
"""
import html
import re


e = html.escape
PATH = "netsuper/"
LABEL = "まとめて届く店で買えるもの（日用品・食品・ペット）"
GROUP = "daily"        # 載せる大分類（config の groups の id）
SHOP_MIN = 20          # 今日の出品がある商品がこの数に満たない店は載せない
OFFER_MIN = 2          # 店の出品がこの数に満たない見出しは載せない
# 重い物・かさばる物：先頭にまとめて出すカタログ（見出し, カタログの id）。ここに無いものは、もとのまとまりに出す
HEAVY = [
    ("drink", "水・お茶・炭酸水・ジュース・豆乳", ["water", "ocha", "tansan", "cider", "calpis", "bireleys", "super-h2o", "dodecamin", "tropicana",
                                  "salty-lychee", "loves-sports", "gogo-royal-milk", "mets", "pocari", "ichinichi-yasai", "yasai-seikatsu", "kagome-tomato-juice",
                                  "juujitsu-yasai", "delmonte-tomato-juice", "tomato-juice-can", "kikkoman-tonyu", "marusan-tonyu", "marukome-amazake"]),
    ("laundry", "洗剤・柔軟剤・漂白剤", ["detergent", "top-powder", "topclear", "nanox", "newbeads", "acron", "emal", "bright", "widehaiter",
                              "flair", "iroka", "soflan", "softener", "sentakuso-haiter", "eri-sode", "dish-detergent", "magica", "joy-jokin", "mama-lemon"]),
    ("litter", "猫砂・ペットシート", ["nekosuna", "deosand", "kimiomoi-sand", "nyantomo", "petsheet", "deosheet", "deotoilet-sheet", "kimiomoi-sheet"]),
    ("paper", "紙製品", ["elleair-toilet", "crecia-toilet", "elleair-tissue", "nepia-tissue", "crecia-tissue", "elleair-kitchen", "crecia-kitchen"]),
]


def short(label: str) -> str:
    """見出しの末尾の長い説明の括弧を省く（例：「お～いお茶 2L（本数は出品ごと）」→「お～いお茶 2L」）"""
    return re.sub(r"（[^（）]*）$", "", label) or label


def rows_of(conf, catalogs) -> tuple[list[dict], list[str]]:
    """載せる行（店 × 見出しごとに、その店で単価がいちばん安い商品）と、載せる店（config の順）。

    catalogs は [(カタログ, capsules.build_pages の返り値)]。出品の新しさの条件は、商品ページと同じ（capsules._current）
    """
    shops = conf.get("bundle_shops", [])
    found: dict = {}  # (店, カタログ, 見出し) → [(商品のまとめ, その店の出品)]
    cats = {}
    for cg, summ in catalogs:
        if cg["group"] != GROUP or cg.get("alcohol"):  # お酒は、注意書きのあるお酒のページだけで見せる
            continue
        cats[cg["id"]] = cg
        for s in summ:
            for o in s["offers"]:
                if o["shop"] in shops:
                    found.setdefault((o["shop"], cg["id"], s["fl"]["group"]), []).append((s, o))
    count = {sh: len({(c, s["fl"]["id"]) for (x, c, _), lst in found.items() if x == sh for s, _ in lst}) for sh in shops}
    rows = []
    for (shop, cid, gid), lst in found.items():
        if count[shop] < SHOP_MIN or len(lst) < OFFER_MIN:
            continue
        s, o = min(lst, key=lambda x: (x[1]["per_cup"], x[1]["price"], x[0]["fl"]["id"]))
        label = next((g["label"] for g in cats[cid]["groups"] if g["id"] == gid), "")
        rows.append({"shop": shop, "cat": cats[cid], "gid": gid, "label": label, "s": s, "o": o,
                     "n": len({x["fl"]["id"] for x, _ in lst})})
    order = {(cid, g["id"]): (i, j) for i, (cid, cg) in enumerate(cats.items()) for j, g in enumerate(cg["groups"])}
    rows.sort(key=lambda r: (order.get((r["cat"]["id"], r["gid"]), (0, 0)), shops.index(r["shop"])))
    return rows, [sh for sh in shops if any(r["shop"] == sh for r in rows)]


def build(conf, catalogs, write, updated: str) -> list[str]:
    """/netsuper/ を書き、載せた店の名前を返す。載せる行が無いとき（bundle_shops が無い・出品が少ない）は書かずに空を返す"""
    from .capsules import SHIP, _pc
    from .site import _pic, fold_toc, group_crumb, page, yen
    rows, shops = rows_of(conf, catalogs)
    if not rows:
        return []

    def card(r):
        cg, s, o, best = r["cat"], r["s"], r["o"], r["s"]["best"]
        pu = e(cg["price_unit"])
        lab, cls = SHIP.get(o["shipping"], SHIP[1])

        def qty(x):
            return f'{x["boxes"]}{e(s["pk"])}・{x["cups"]}{e(cg["unit"])}分 {yen(x["price"])}'
        same = best["per_cup"] >= o["per_cup"]
        total = ('<span class="badge good">サイト全体の最安と同じ</span>' if same else
                 f'<span class="small">サイト全体の最安 <b>{_pc(best["per_unit"])}円/{pu}</b></span>'
                 f'<span class="ms">{qty(best)}</span>')
        more = f'（この店の{r["n"]}商品の中で最安）' if r["n"] > 1 else ""
        return (f'<div class="card crow" data-shop="{shops.index(r["shop"])}">{_pic(s["img"], 80)}'
                f'<div class="cmain"><h3><a href="../{cg["dir"]}/{s["fl"]["id"]}/index.html">{e(s["fl"]["name"])}</a></h3>'
                f'<p class="muted small"><a href="../{cg["dir"]}/index.html#s-{e(r["gid"])}">{e(cg["hub_name"])}：{e(short(r["label"]))}</a>{more}</p>'
                f'<p class="small">{e(r["shop"])} <span class="badge {cls}">{lab}</span></p>'
                # 商品ページの表は安い順に 25 件までで、この店の出品が載らないことがあるため、販売ページへのリンクをここに置く
                f'<a class="buy sm" href="{e(o["url"])}" target="_blank" rel="sponsored noopener">この店の販売ページへ ›</a></div>'
                f'<div class="cprice"><span class="ms">この店の最安</span><b>{_pc(o["per_unit"])}円/{pu}</b>'
                f'<span class="ms">{qty(o)}</span>{total}</div></div>')

    # まとまり：先頭に重い物・かさばる物、続けて config の中分類（sections）の小さなまとまり（subs）の順
    g = next(x for x in conf["groups"] if x["id"] == GROUP)
    heavy = {cid for _, _, ids in HEAVY for cid in ids}
    parts = [("heavy", "重い物・かさばる物", [(i, n, ids) for i, n, ids in HEAVY])]
    for sec in g.get("sections", []):
        subs = [(sub["id"], sub["name"], [c for c in sub["ids"] if c not in heavy]) for sub in sec.get("subs", [])]
        listed = {c for sub in sec.get("subs", []) for c in sub["ids"]} | heavy
        rest = [cg["id"] for cg, _ in catalogs if cg["group"] == GROUP and cg.get("section") == sec["id"] and cg["id"] not in listed]
        parts.append((sec["id"], sec["name"], subs + [("other", "その他", rest)]))
    toc, out = [], ""
    for pid, pname, subs in parts:
        inner, chips = "", []
        for sid, sname, ids in subs:
            xs = sorted((r for r in rows if r["cat"]["id"] in ids), key=lambda r: ids.index(r["cat"]["id"]))
            if not xs:
                continue
            chips.append((f"{pid}-{sid}", sname))
            inner += (f'<section class="ser" id="{pid}-{sid}"><h3 class="subh">{e(sname)} <span class="muted small">{len(xs)}件</span></h3>'
                      f'<div class="clist">{"".join(map(card, xs))}</div></section>')
        if inner:
            out += f'<section class="ser" id="{pid}"><h2>{e(pname)}</h2>{inner}</section>'
            toc.append((pid, pname, chips))
    # 結論：店ごとに、載せた種類の数と、そのうち単価がサイト全体の最安と同じ種類の数
    same = {sh: sum(r["shop"] == sh and r["s"]["best"]["per_cup"] >= r["o"]["per_cup"] for r in rows) for sh in shops}
    many = {sh: sum(r["shop"] == sh for r in rows) for sh in shops}
    # 載せた種類の数が店ごとに大きく違うので、件数だけで「いちばん」とは書かず、割合も並べる
    lead = '<p class="small">店ごとの載せた種類の数と、そのうち単価がサイト全体の最安と同じ数：</p>'
    sumtab = ('<div class="tablewrap"><table class="list compat"><thead><tr><th>店</th><th>種類</th><th>うち最安と同じ</th></tr></thead><tbody>'
              + "".join(f'<tr><td>{e(sh)}</td><td>{many[sh]}</td><td>{same[sh]}（{same[sh] * 100 // many[sh]}%）</td></tr>' for sh in shops) + '</tbody></table></div>')
    opts = "".join(f'<option value="{i}">{e(sh)}（{sum(r["shop"] == sh for r in rows)}件）</option>' for i, sh in enumerate(shops))
    names = "・".join(shops)
    # カードごとに繰り返していたインラインスタイルは、このページだけの <style> 1 か所にまとめ、値段の欄の補足の class は同じ見た目の「ms」に縮める（/netsuper/ を軽くする。BACKLOG 0seo）
    body = f"""<style>.cmain>p.muted a{{display:inline-block;padding:5px 0}}.cprice .small b{{font-size:1rem}}</style><h1>まとめて届く店で買えるものと、1個・1本・100mLあたりなどの最安</h1>
<p>日用品や食品をまとめて注文できる店（{e(names)}）の出品を種類ごとに並べ、その店の最安の単価をサイト全体の最安と比べます（価格は<a href="../about/data/index.html">{e(updated)} 時点</a>）。</p>
{lead}{sumtab}
<div class="summary"><b>見かた</b><ul>
<li>「この店の最安」は、その店の出品のうち、単価（1本・1L・100gあたりなど）がいちばん安いものです。まとめ買いの出品も含みます。</li>
<li>「サイト全体の最安」は、Yahoo!ショッピングの中で当サイトが見つけた、同じ商品の最安の単価です。ほかの通販サイトや実店舗の価格は含みません。</li>
<li>単価は商品の価格だけで計算し、送料・ポイントを含みません。「送料別」の出品は送料が別にかかり、別々の店で買うと店ごとに送料がかかることがあります。送料の条件は販売ページでご確認ください。</li></ul></div>
<div class="fbox" id="nsbox" hidden><label for="nss">店で絞り込む</label><select id="nss" style="max-width:100%;min-height:44px;padding:8px;font:inherit"><option value="">すべての店（{len(rows)}件）</option>{opts}</select></div>
{fold_toc(toc)}
{out}
<h2>関連ページ</h2><ul class="guidelist"><li><a href="../{GROUP}/index.html">{e(g["name"])}の価格比較</a></li></ul>
<p class="muted small">※ 価格はYahoo!ショッピングの公開情報から自動で取得しています（商品ごとに順に取得。このページの更新：{e(updated)}。取り方は<a style="display:inline-block;padding:3px 0" href="../about/data/index.html">価格の取り方とデータの決まり</a>）。今日の出品が少ない店・種類は載せていません。当サイトは、商品を実際に購入・使用していません。</p>
{FILTER_JS}"""
    write(f"{PATH}index.html",
          page(conf, "まとめて届く店で買える日用品・食品・ペット用品の単価比較", body, 1,
               f"{names}で買える日用品・食品・ペット用品を、その店の最安の単価と、Yahoo!ショッピングの中で見つけたサイト全体の最安の単価で比べます。", updated,
               [group_crumb(conf, GROUP), ("まとめて届く店で買えるもの", PATH)]))
    return shops


# 店ごとの絞り込みと、まとまりごとに先頭 5 件だけを出して残りを畳む動き（ボタンで開く）。
# JS が動かない環境では絞り込みの欄を出さず（hidden のまま）、全件が見える
FILTER_JS = r"""<script>(function(){var MAX=5,s=document.getElementById("nss"),all=function(q,n){return[].slice.call((n||document).querySelectorAll(q))};
document.getElementById("nsbox").hidden=false;
var subs=all("section.ser section.ser").map(function(x){var b=document.createElement("button"),o={el:x,open:false,btn:b,cards:all(".crow",x),cnt:x.querySelector("h3 .muted")};
b.type="button";b.style.cssText="display:block;width:100%;min-height:44px;margin-top:10px;font:inherit;font-weight:700;color:inherit;background:none;border:1px solid currentColor;border-radius:12px;cursor:pointer";
b.addEventListener("click",function(){var c=o.cards.filter(hit)[MAX];o.open=true;f();if(c)c.querySelector("a").focus()});x.appendChild(b);return o});
function hit(c){return!s.value||c.dataset.shop===s.value}
function f(){subs.forEach(function(o){var n=0;o.cards.forEach(function(c){var h=hit(c);if(h)n++;c.style.display=h&&(o.open||n<=MAX)?"":"none"});
o.el.hidden=!n;o.cnt.textContent=n+"件";o.btn.style.display=!o.open&&n>MAX?"block":"none";o.btn.textContent="残りの"+(n-MAX)+"件を表示"});
all("main>section.ser").forEach(function(x){x.hidden=!all("section.ser",x).some(function(y){return!y.hidden})});
all(".subtoc a").forEach(function(a){a.style.display=document.getElementById(a.getAttribute("href").slice(1)).hidden?"none":""})}
s.addEventListener("change",f);f()})();</script>"""
