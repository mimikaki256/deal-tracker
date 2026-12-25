"""本体の型番から消耗品を探す機能（BACKLOG 0k）

カタログの compat（本体の型番 → 使える純正の消耗品）を全カタログ分まとめて、
  - 検索データ /taiou/models.json と、それを読む入力欄の部品（finder_html・/assets/models.js）
  - 型番ごとのページ /kaden/model/<型番>/（大分類が家電のカタログの型番だけ）
を作る。対応表そのもの（どの型番にどれが使えるか）は、各カタログの compat だけに書く。
"""
import functools
import hashlib
import html
import json
import re
import unicodedata

e = html.escape
DATA_V = "zzMODELVzz"  # models.json の版の仮の文字（site._write・site._patch_late が中身のハッシュに差し替える）
GROUP = "kaden"  # 入力欄を上部に出し、型番ごとのページを作る大分類（config の groups の id）

# 見つからない型番のときに案内する、メーカー公式の消耗品のページ（2026-12-15 にページを開いて確認したものだけ）
OFFICIAL = [
    ("パナソニック（消耗品・別売品）", "https://panasonic.jp/consumables/"),
    ("シャープ（空気清浄機の付属品・消耗品）", "https://cocorostore.jp.sharp/options/kuusei"),
    ("シャープ（掃除機の付属品・消耗品）", "https://cocorostore.jp.sharp/options/souji"),
    ("ダイキン（フィルタ・別売品）", "https://ec.daikinaircon.com/betubai2/index.html"),
    ("キヤノン（インクカートリッジの検索）", "https://personal.canon.jp/product/supply/ink"),
    ("ブラザー（インクカートリッジ）", "https://direct.brother.co.jp/shop/r/r-printer-supply-ink-cartridge/"),
    ("エプソン（プリンター消耗品）", "https://www.epson.jp/products/supply/shoumouhin/"),
    ("クリンスイ（カートリッジ交換ガイド）", "https://cleansui.com/cartridge-guide"),
    ("トレビーノ（カセッティシリーズのカートリッジ）", "https://www.torayvino.com/cartridge/cassetty/"),
    ("ブリタ（フィルターカートリッジ）", "https://www.brita.co.jp/%E8%A3%BD%E5%93%81%E4%B8%80%E8%A6%A7/%E3%83%95%E3%82%A3%E3%83%AB%E3%82%BF%E3%83%BC%E3%82%AB%E3%83%BC%E3%83%88%E3%83%AA%E3%83%83%E3%82%B8"),
]


@functools.lru_cache(maxsize=None)  # 同じ型番を何度も照合するので覚えておく（引数の文字列だけで決まる）
def model_key(body: str) -> str:
    """型番の照合キー。全角・半角、大文字・小文字、ハイフン、空白の違いだけをまとめる（models.js の key と同じ規則）"""
    return re.sub(r"[\s\-\u2010-\u2015\u2212ー]", "", unicodedata.normalize("NFKC", body)).upper()


def entries(catalogs) -> list[dict]:
    """全カタログの対応表を、照合キーが同じ型番ごとに 1 つにまとめる（型番の自然な順）

    返す要素：key・body（表示する型番）・rows（capsules.compat_index の要素。カタログ・行ごと）
    """
    from . import capsules
    out: dict = {}
    for cg, summ in catalogs:
        for x in capsules.compat_index(cg, summ):
            k = model_key(x["body"])
            if k:
                out.setdefault(k, {"key": k, "body": x["body"], "rows": []})["rows"].append(x)
    return sorted(out.values(), key=lambda m: natural(m["body"]))


def natural(body: str) -> list:
    """並べ替え用（MD9 → MD10 の順にする）"""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.findall(r"\d+|\D+", body.upper())]


def model_path(body: str) -> str:
    """型番ごとのページのパス。照合キーの小文字（ハイフン・空白の書き方が変わっても URL は同じ）。
    英数字以外（+ や / など）を含む型番は、別の型番と重ならないよう、キーから作った 6 文字を付ける"""
    k = model_key(body)
    s = re.sub(r"[^A-Z0-9]", "", k)
    return f'{GROUP}/model/{s.lower()}{"" if s == k else "-" + hashlib.sha1(k.encode()).hexdigest()[:6]}/'


def has_page(x: dict) -> bool:
    """compat_index の 1 要素に、型番ごとのページを作るだけの中身（家電のカタログで、値段の取れた消耗品が 1 つ以上）があるか"""
    return x["cat"]["group"] == GROUP and any(sm for _, sm in x["items"])


def pairs(m: dict) -> list[tuple]:
    """型番 1 つ分の消耗品 [(compat_index の要素, 消耗品, 今日のまとめ or None)]（重複なし）"""
    out: dict = {}
    for x in m["rows"]:
        for fl, sm in x["items"]:
            out.setdefault((x["cat"]["id"], fl["id"]), (x, fl, sm))
    return list(out.values())


def representatives(ents: list[dict]) -> set:
    """検索に載せる型番（照合キーの集合）。シリーズごとに代表 1 つ（ユーザーの決定 2026-12-15）。

    シリーズ＝型番の最初の数字より前（ES-LV・KI-RX など）と、使える消耗品の組の両方が同じ型番。消耗品が違えば中身も違うので別に数える。
    代表は型番の自然な順でいちばん前。対応表だけで決まるので、価格や出品の有無が変わっても代表は変わらない
    """
    best: dict = {}
    for m in ents:
        items = frozenset((x["cat"]["id"], fl["id"]) for x, fl, _ in pairs(m))
        k, v = (re.match(r"[^0-9]*", m["key"]).group(0), items), (natural(m["key"]), m["key"])
        if k not in best or v < best[k]:
            best[k] = v
    return {v[1] for v in best.values()}


def buy_text(cat: dict, sm: dict, o: dict) -> str:
    """出品 1 件の「何箱・何個分でいくら」。例：1箱 2個分"""
    return f'{o["boxes"]}{sm["pk"]}・{o["cups"]}{cat["unit"]}分'


def write_data(conf, ents: list[dict], write) -> None:
    """検索データ（/taiou/models.json）と、入力欄の JS（/assets/models.js）を書く。URL はサイトのルートからの相対"""
    from .capsules import _pc, body_anchor
    from .site import yen

    def item(x, fl, sm):
        cg = x["cat"]
        d = {"t": x["kind"], "n": fl["name"]}
        if sm:
            def price(o):
                return f'{buy_text(cg, sm, o)} {yen(o["price"])}（{_pc(o["per_unit"])}円/{cg["price_unit"]}）'
            d["u"] = f'{cg["dir"]}/{fl["id"]}/'
            d["p"] = price(sm["box"])
            if sm["bulk"]:
                d["q"] = price(sm["bulk"])
        return d

    out = []
    for m in ents:
        x = m["rows"][0]
        page = {"g": model_path(m["body"])} if any(has_page(r) for r in m["rows"]) else {}
        out.append({**page, "b": m["body"], "k": m["key"], "s": "、".join(dict.fromkeys(r["series"] for r in m["rows"])),
                    "a": "、".join(dict.fromkeys(r["status"] for r in m["rows"] if r["status"])),
                    "u": f'{x["cat"]["dir"]}/{x["cat"]["compat"]["dir"]}/#{body_anchor(x["body"])}', "i": [item(*p) for p in pairs(m)]})
    data = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    from .site import set_late
    set_late(DATA_V, data)  # 入力欄の data-v（models.json?v=）は、この中身のハッシュ
    write("taiou/models.json", data)
    write("assets/models.js", FINDER_JS)


def build_model_pages(conf, catalogs, write, updated: str) -> list[str]:
    """型番ごとのページ（/kaden/model/<型番>/）を書き、検索に載せるページのパスを返す。has_page に当たる型番だけ作る。

    値段の取れた消耗品が 1 つだけの型番は、同じ消耗品を使う型番どうしで中身がほぼ同じになるので、noindex にして sitemap に入れない。
    同じシリーズの型番どうしも同じ理由で、代表 1 つだけを検索に載せる（representatives）。ページと URL はすべて残す
    """
    from .capsules import SHIP, _mlabel, _pc, body_anchor, source_html
    from .common import shop_html
    from .site import _guide_bar, group_crumb, page, yen
    ents = [m for m in entries(catalogs) if any(has_page(x) for x in m["rows"])]
    users: dict = {}  # 消耗品 → それを使う型番
    sect: dict = {}  # (消耗品, 型番) → その型番が載っている対応表の見出し（カタログの compat の見出し）
    for m in ents:
        for x, fl, _ in pairs(m):
            users.setdefault((x["cat"]["id"], fl["id"]), []).append(m)
            sect[(x["cat"]["id"], fl["id"], m["key"])] = x["series"]
    reps = representatives(ents)
    fam: dict = {}  # (カタログ, 型番の最初の数字より前) → その型番の並び（型番の自然な順）。同じシリーズで消耗品が違う型番へのリンク（kin_html）に使う
    for m in ents:
        pre = re.match(r"[^0-9]*", m["key"]).group(0)
        if pre and pre != m["key"]:
            for cid in dict.fromkeys(x["cat"]["id"] for x in m["rows"]):
                fam.setdefault((cid, pre), []).append(m)
    gpick = guide_picker(conf)
    r = "../../../"

    def offer_row(label, cg, sm, o):
        lab, cls = SHIP.get(o["shipping"], SHIP[1])
        return (f'<tr><td>{label}<div class="muted small">{e(buy_text(cg, sm, o))}</div></td><td><b>{yen(o["price"])}</b><div class="small"><b>{_pc(o["per_unit"])}円</b>/{e(cg["price_unit"])}</div></td>'
                f'<td>{shop_html(o["shop"])}<div><span class="badge {cls}">{lab}</span></div>'
                f'<a class="buy sm" href="{e(o["url"])}" target="_blank" rel="sponsored noopener">販売ページへ ›</a></td></tr>')

    def block(m, x, fl, sm, kind):
        cg = x["cat"]
        first = f' <span class="badge">{e(cg["compat"]["first_label"])}</span>' if x["first"] == fl["id"] and cg["compat"].get("first_label") else ""
        head = f'<h2>{e(x["kind"]) + "：" if kind and x["kind"] not in fl["name"] else ""}{e(fl["name"])}{first}</h2>'
        months = (f'<p class="small">交換目安：1{e(cg["unit"])}で約{e(_mlabel(fl))}（メーカーの目安）'
                  + (f'。1か月あたり 約{sm["box"]["per_cup"] / fl["months"]:,.0f}円' if sm else "") + '</p>') if fl.get("months") and cg.get("month_label") else ""
        if not sm:
            return head + '<p class="muted">今日の出品はありません。</p>' + months
        box, bulk = sm["box"], sm["bulk"]
        table = ('<div class="tablewrap ans1"><table class="list compat"><thead><tr><th>買い方</th><th>価格・単価</th><th>ショップ</th></tr></thead><tbody>'
                 + offer_row(f'{box["boxes"]}{e(sm["pk"])}で買う最安', cg, sm, box)
                 + (offer_row("まとめ買いの最安", cg, sm, bulk) if bulk else "") + '</tbody></table></div>')
        return (head + table + months
                + f'<p class="small"><a href="{r}{cg["dir"]}/{fl["id"]}/">{e(fl["name"])}のすべての出品と価格の推移を見る ›</a></p>'
                + others_html(m, users[(cg["id"], fl["id"])], (cg["id"], fl["id"])))

    def heads(lst, depth=1):
        """型番を、型番の頭（ES-G・VC-P など。英字のあと、区切りの次の英字 depth 字まで）で区切る [(見出し, 型番の並び)]。
        型番の文字だけで決めるので、シリーズの推測はしない（見出しも「〜で始まる型番」と書く）。
        区切りが 1 つしかできないとき（EW-DA・EW-DE… がみな EW-D）は 1 字深く区切り、それでも 1 つなら見出しなし。
        100 個以上ある区切り（ES-G の 144 個など）は、その中をさらに 1 字深く区切る（3 字まで）"""
        out: dict = {}
        for o in lst:
            b = unicodedata.normalize("NFKC", o["body"]).upper()
            w = re.match(r"[A-Z]*", b).group(0)
            rest = b[len(w):]
            nxt = re.sub(r"^[\s\-\u2010-\u2015\u2212ー]+", "", rest)
            g = out.setdefault((w, re.match(r"[A-Z]*", nxt).group(0)[:depth]), {"sep": [], "lst": []})
            g["sep"].append(rest[:1] != nxt[:1])
            g["lst"].append(o)
        if len(out) < 2:
            return heads(lst, depth + 1) if depth < 3 and any(len(c) == depth for _, c in out) else [("", lst)]
        res = []  # [(頭の並び, 型番の並び, 区切りごとの並び, 区切りの記号まで, 英字, 深く区切れるか)]。3 個以下の区切りが続くときは 1 つの見出しにまとめる（ES-J・ES-K で始まる型番）
        for (w, c), g in out.items():
            h = w + ("-" if w and sum(g["sep"]) * 2 >= len(g["sep"]) else "")
            if len(c) == depth and len(g["lst"]) <= 3 and res and res[-1][0] and all(len(x) <= 3 for x in res[-1][2]):
                res[-1][0].append(h + c); res[-1][1].extend(g["lst"]); res[-1][2].append(g["lst"])
            elif c and len(c) < depth:  # EW-D のあとが数字（EW-DA などと分けた残り）
                res.append(([], list(g["lst"]), [g["lst"]], h + c, w, False))
            else:
                res.append(([h + c] if c else [], list(g["lst"]), [g["lst"]], h, w, len(c) == depth))
        got = []
        for r_ in res:
            sub = heads(r_[1], depth + 1) if r_[5] and len(r_[0]) == 1 and len(r_[1]) >= 100 and depth < 3 else []
            if len(sub) > 1:
                got += sub
            else:
                got.append(("・".join(r_[0]) + " で始まる型番" if r_[0] else (f'{r_[3]} のあとが数字の型番' if r_[4] else "数字などで始まる型番"), r_[1]))
        return got

    def grouped(lst, ckey):
        """開閉の中の型番（30 個以上のとき）を見出しで区切って並べる。型番が対応表の 2 つ以上の見出しにまたがるときはその見出し（カタログに書いた見出しそのもの）で、
        1 つの見出しの中が 30 個以上なら、さらに型番の頭で区切る（heads）。リンクの数・順は変えない（見出しの中は型番の自然な順）"""
        if len(lst) < 30:
            return pills(lst)
        bysec: dict = {}
        for o in lst:
            bysec.setdefault(sect[ckey + (o["key"],)], []).append(o)
        out = ""
        for s_, l in bysec.items():
            if len(bysec) > 1:
                out += f'<p class="ohd">{e(s_)}（{len(l)}）</p>'
            for h, hl in (heads(l) if len(l) >= 30 else [("", l)]):
                out += (f'<p class="ohd2">{e(h)}（{len(hl)}）</p>' if h else "") + pills(hl)
        return out

    def pills(lst):
        return '<nav class="subtoc">' + "".join(f'<a href="{r}{model_path(o["body"])}">{e(o["body"])}</a>' for o in lst) + '</nav>'

    def others_html(m, users_, ckey):
        """同じ消耗品を使う、ほかの型番へのリンク。押しやすいよう目次と同じ丸いボタン（.subtoc）で並べる。
        13 個以上のときは、同じシリーズ（型番の最初の数字より前が同じ）の型番を 12 個まで出し、残りは開閉の中に全部入れる（リンクは減らさない）。
        開閉の中が 30 個以上なら、見出しで区切って探しやすくする（grouped）"""
        others = [o for o in users_ if o is not m]
        if not others:
            return ""
        osum = f'同じ消耗品を使う、ほかの型番（{len(others)}）'
        if len(others) <= 12:
            return f'<p class="small">{osum}</p>{pills(others)}'
        pre = re.match(r"[^0-9]*", m["key"]).group(0)
        same = [o for o in others if pre and re.match(r"[^0-9]*", o["key"]).group(0) == pre][:12]
        rest = [o for o in others if o not in same]
        top = f'<p class="small">同じシリーズ（{e(re.match(r'[^0-9]*', m['body']).group(0).rstrip('-‐ ') or pre)}）で同じ消耗品を使う型番</p>{pills(same)}' if same else ""
        more = f'同じ消耗品を使う、ほかの型番（あと {len(rest)}）' if same else osum
        return top + f'<details class="small"><summary>{more}</summary>{grouped(rest, ckey)}</details>'

    def sers(o, cid):
        return {x["series"] for x in o["rows"] if x["cat"]["id"] == cid}

    def kin_html(m, ps, n=12):
        """同じシリーズ（同じカタログで、型番の最初の数字より前が同じ）なのに、使える消耗品が 1 つも重ならない型番へのリンク。
        消耗品が重なる型番は others_html で出しているので、ここには出さない。型番の自然な順で前後の近いものを n 個まで
        （どの型番もシリーズの前後の型番からリンクされるようにする。被リンクの少ない型番ページを減らす）。
        数字より前が 2 字以下（ES・HD・EP など）だと別の製品まで同じ頭になる（ES は数字品番のシェーバーとスピンネット）ので、
        対応表の見出し（compat の series）も 1 つ以上同じ型番だけにする"""
        pre = re.match(r"[^0-9]*", m["key"]).group(0)
        if not pre or pre == m["key"]:
            return ""
        linked = {o["key"] for x, fl, _ in ps for o in users[(x["cat"]["id"], fl["id"])]}
        short = len(pre) <= 2
        lst = {o["key"]: o for cid in dict.fromkeys(x["cat"]["id"] for x in m["rows"]) for o in fam.get((cid, pre), [])
               if (o["key"] not in linked or o is m) and (not short or o is m or sers(o, cid) & sers(m, cid))}
        if len(lst) < 2:
            return ""
        lst = sorted(lst.values(), key=lambda o: natural(o["body"]))
        i = lst.index(m)
        lo = max(0, min(i - n // 2, len(lst) - 1 - n))
        near = [o for o in lst[lo:lo + n + 1] if o is not m][:n]
        name = re.match(r"[^0-9]*", m["body"]).group(0).rstrip("-‐ ") or pre
        more = f'（全 {len(lst) - 1} 型番のうち、型番の近い {len(near)} 型番）' if len(lst) - 1 > len(near) else ""
        return (f'<h2>同じシリーズ（{e(name)}）で、使える消耗品が違う型番</h2>'
                f'<p class="small">{e(m["body"])} の消耗品とは別の品番を使う型番です{more}。</p>{pills(near)}')

    def row_foot(x):
        """対応表の行の注記・出典（同じ行の消耗品をまとめて 1 回だけ出す）"""
        return (f'<p class="muted small">{e(x["row"]["note"])}</p>' if x["row"].get("note") else "") + source_html(x["row"])

    def model_title(body_, klist, limit=48):
        """title（サイト名を除く）。消耗品の種類を全部並べると 48 字を超えるときは、入るだけ並べて「など」、1 つも入らなければ種類の数にする（BACKLOG 0seo）"""
        for n in range(len(klist), 0, -1):
            t = f'{body_} に使える純正の消耗品（{"・".join(klist[:n])}{"" if n == len(klist) else "など"}）と最安値'
            if len(t) <= limit:
                return t
        return f'{body_} に使える純正の消耗品と最安値（{len(klist)}種類）'

    urls = []
    for m in ents:
        ps = pairs(m)
        klist = list(dict.fromkeys(x["kind"] for x, _, _ in ps))
        kinds = "・".join(klist)
        blocks = "".join("".join(block(m, *p, len(klist) > 1) for p in ps if p[0] is x) + row_foot(x) for x in m["rows"])
        blocks = with_toc(blocks)
        series = "、".join(dict.fromkeys(x["series"] for x in m["rows"]))
        status = "、".join(dict.fromkeys(x["status"] for x in m["rows"] if x["status"]))
        names = "、".join(dict.fromkeys(fl["name"] for _, fl, _ in ps))
        tables = "".join(f'<li><a href="{r}{c["dir"]}/{c["compat"]["dir"]}/#{body_anchor(x["body"])}">{e(c["compat"]["h1"])}</a></li>'
                         for x, c in {x["cat"]["id"]: (x, x["cat"]) for x in m["rows"]}.values())
        # この型番に関係するガイドは、下の _guide_bar で自分で出す（site._with_guides は kaden/model/ を対象にしない）
        body = f"""<h1>{e(m["body"])} に使える純正の消耗品と最安値</h1>
<p><b>{e(m["body"])}</b>{f"（{e(status)}）" if status else ""} に使える、メーカー純正の消耗品（{e(kinds)}）の今日の最安です（{e(updated)} 時点）。</p>
{blocks}{_guide_bar(gpick(m), r)}
<h2>対応表</h2><p>{e(m["body"])} は、{e(series)}の型番です。対応する型番は、メーカー公式の情報で確認したものです。</p><ul class="guidelist">{tables}</ul>
{kin_html(m, ps)}{finder_html(r, updated, m["body"], "ほかの本体の型番で、使える消耗品を探す")}
<p class="muted small">※ 価格はYahoo!ショッピングの公開情報から自動で取得しています（商品ごとに順に取得。このページの更新：{e(updated)}。取り方は<a href="{r}about/data/index.html">価格の取り方とデータの決まり</a>）。送料・ポイントは含みません。ご購入の前に、本体の型番と消耗品の品番をメーカーの公式情報でご確認ください。互換品は含めていません。当サイトは、商品を実際に購入・使用していません。</p>"""
        u = model_path(m["body"])
        hidden = sum(1 for _, _, sm in ps if sm) < 2 or m["key"] not in reps
        write(f"{u}index.html",
              page(conf, model_title(m["body"], klist), body, 3,
                   model_desc(series.split("、")[0], m["body"], names, ps), updated,
                   [group_crumb(conf, GROUP), ("本体の型番で探す", "taiou/"), (m["body"], u)], noindex=hidden,
                   ld=None if hidden else model_ld(conf, m["body"], ps)))
        if not hidden:
            urls.append(u)
    return urls


def model_ld(conf, body: str, ps: list[tuple]):
    """型番ページの ItemList（JSON-LD）：検索に出す消耗品のページ（出品が THIN_OFFERS 件より多いもの）を、ページに出す順で（URL と名前だけ。価格・評価は付けない）。2 つ未満なら付けない"""
    from .capsules import THIN_OFFERS
    base = conf["site"].get("base_url", "").rstrip("/")
    seen = dict.fromkeys(f'{base}/{x["cat"]["dir"]}/{fl["id"]}/' for x, fl, sm in ps if sm and sm.get("n", 0) > THIN_OFFERS)
    names = {f'{base}/{x["cat"]["dir"]}/{fl["id"]}/': fl["name"] for x, fl, sm in reversed(ps) if sm}
    if not base or len(seen) < 2:
        return None
    return {"@context": "https://schema.org", "@type": "ItemList", "name": f"{body} に使える純正の消耗品",
            "numberOfItems": len(seen),
            "itemListElement": [{"@type": "ListItem", "position": i, "url": u, "name": names[u]} for i, u in enumerate(seen, 1)]}


def with_toc(blocks: str) -> str:
    """消耗品が 3 つ以上ある型番ページの目次。最初の消耗品の表のすぐ後に入れる（スマホの最初の画面に、説明と 1 つめの最安が入るように）。
    ここで目次を作るので、site._with_toc は型番ページの先頭（h1 の直後）に目次を入れない"""
    heads = re.findall(r"<h2>(.*?)</h2>", blocks)
    if len(heads) < 3:
        return blocks
    n = iter(range(1, len(heads) + 1))
    blocks = re.sub(r"<h2>", lambda _: f'<h2 id="c{next(n)}">', blocks)
    nav = ('<nav class="subtoc" id="toc" aria-label="この型番に使える消耗品">'
           + "".join(f'<a href="#c{i}">{re.sub(r"<[^>]+>", "", h)}</a>' for i, h in enumerate(heads, 1)) + '</nav>')
    i = blocks.find('<h2 id="c2">')
    return blocks[:i] + nav + blocks[i:]


def guide_picker(conf):
    """型番ページに出す選び方ガイドを返す関数（m → ガイドのリスト。多くて 3 本、無ければ空）。

    型番の消耗品が入っているカタログごとに、カタログの一覧ページと同じ決め方（site._guides_for、無ければ同じ形・同じ種類のカタログのもの）で選び、
    さらに記事の <!-- for: --> に taiou（本体の型番で探す）を書いたガイドを足す。
    大分類「家電」全体のガイド（ドライヤー・電気ケトルの選び方など）は、その型番の消耗品と関係が無いので出さない
    """
    from . import site
    heads, kin, skin = site._guide_heads(), site._form_kin(conf), site._sub_kin(conf)
    memo: dict = {}

    def for_cat(c):
        if c not in memo:
            gs = site._guides_for(heads, c)
            if not gs and c in kin:
                gs = [g for k in kin[c] for g in site._guides_for(heads, k)]
            if not gs and c in skin:
                gs = [g for k in skin[c][1] for g in site._guides_for(heads, k) if g["tag"] in (skin[c][0], "howto")]
            memo[c] = gs
        return memo[c]

    common = [g for g in heads if "taiou" in g["for"]]

    def pick(m):
        got = {g["slug"]: g for x in m["rows"] for g in for_cat(x["cat"]["dir"].split("/")[0])}
        got.update({g["slug"]: g for g in common})
        return sorted(got.values(), key=lambda g: (not g["main"], g["slug"]))[:3]
    return pick


DESC_MAX = 120  # description の目安の字数（BACKLOG 0aim）


def model_desc(series: str, body: str, names: str, ps: list[tuple]) -> str:
    """型番ごとのページの description。120 字以内ならこれまでどおり品番を全部並べる。

    長いときだけ、種類（compat の kind）ごとに「インク5種（品番ほか）」とまとめ、まだ長ければ例の品番を外し、最後に系列名を外す。
    品番はカタログの name をそのまま使い、途中で切らない
    """
    tail = "の今日の最安値と単価、まとめ買いの最安がわかります。"
    d = f"{series}の {body} に使える純正の消耗品（{names}）{tail}"
    if len(d) <= DESC_MAX:
        return d
    groups: dict = {}
    for x, fl, _ in ps:
        g = groups.setdefault(x["kind"], [])
        if fl["name"] not in g:  # 複数のカタログに同じ品番があっても 1 つと数える
            g.append(fl["name"])
    for ex in (True, False):
        part = "・".join(f"{k}{len(v)}種（{v[0]}ほか）" if len(v) > 1 and ex else f"{k}{len(v)}種" if len(v) > 1
                         else f"{k}（{v[0]}）" if ex else k for k, v in groups.items())
        for head in (f"{series}の {body}", body):
            d = f"{head} に使える純正の{part}{tail}"
            if len(d) <= DESC_MAX:
                return d
    return d


def kinds_text(rows: list[dict], n: int = 4) -> str:
    """探せる消耗品の例（対応表の型番が多い種類から n 個）。rows は compat_index の行"""
    ks = [x["kind"] for x in rows]
    top = sorted(dict.fromkeys(ks), key=lambda k: -ks.count(k))
    return "・".join(top[:n]) + ("など" if len(top) > n else "") + "を探せます" if top else ""


def finder_html(r: str, updated: str, example: str, heading: str = "", table: bool = False,
                what: str = "", level: int = 2) -> str:
    """型番の入力欄（JS が無いときは出さず、対応表へのリンクだけ）。r はルートへの相対パス（"../" など）

    何を入れて何が出る欄なのかが一目でわかるように、見出し・入力欄の名前・ボタンの文字で書く（小さい注記だけに頼らない）。
    what は見出しの下に出す、探せる消耗品の例（kinds_text）。level は見出しの段（h2／h3）
    example は入力例の型番（そのページに合う本物の型番）。table=True は /taiou/ の表（#tb）も同じ語で絞り込む
    updated は今は使わない（models.json の版は中身のハッシュ。DATA_V）。呼び出し側に合わせて残している
    """
    ver = hashlib.sha1(FINDER_JS.encode()).hexdigest()[:8]
    links = "".join(f'<li><a href="{e(u)}" target="_blank" rel="noopener">{e(n)}</a></li>' for n, u in OFFICIAL)
    return (f'<section class="mfind" id="mfind" data-r="{r}" data-v="{DATA_V}"{" data-table" if table else ""}>'
            + (f'<h{level} class="mhead"><span aria-hidden="true">🔍</span> {e(heading)}</h{level}>' if heading else "")
            + (f'<p class="mwhat">{e(what)}</p>' if what else "")
            + f'<form class="sbox" role="search" hidden><label for="mfq">本体の型番を入力</label><input id="mfq" type="search" placeholder="例：{e(example)}" autocomplete="off" maxlength="60">'
            f' <button type="submit">消耗品を探す</button></form>'
            f'<p class="muted small">使えるメーカー純正品と、今日の最安を表示します。大文字・小文字やハイフンの有無は気にせず入力できます。</p>'
            f'<div class="mres" aria-live="polite"></div>'
            f'<div class="mnone" hidden><p class="small">メーカー公式の消耗品のページで確かめられます（外部サイト）：</p><ul class="small">{links}</ul></div>'
            + ("" if table else f'<p class="small"><a href="{r}taiou/index.html">型番の一覧（対応表）を見る ›</a></p>')
            + f'</section><script src="{r}assets/models.js?v={ver}" defer></script>')


# 入力欄の動き。データも入力値も textContent で入れる（HTML として解釈させない）
FINDER_JS = r"""(function(){
function key(s){s=String(s||"");s=s.normalize?s.normalize("NFKC"):s;return s.replace(/[\s\-\u2010-\u2015\u2212ー]/g,"").toUpperCase()}
// 0＝同じ型番 1＝前方一致 2＝入力の方が長い（末尾に色の記号などが付いた形） 3＝途中が一致 -1＝一致しない
function rank(m,k){if(!k)return -1;if(m===k)return 0;if(m.indexOf(k)===0)return 1;if(m.length>=4&&k.indexOf(m)===0)return 2;return m.indexOf(k)>0?3:-1}
function find(list,text){var k=key(text),same=[],near=[];list.forEach(function(m){var r=rank(m.k,k);if(r===0)same.push(m);else if(r>0&&k.length>1)near.push([r,m])});
near.sort(function(a,b){return a[0]-b[0]});return{key:k,same:same,near:near.map(function(x){return x[1]})}}
if(typeof window==="undefined"||typeof document==="undefined"){return}
window.plModels={key:key,rank:rank,find:find};
function el(tag,text,cls){var n=document.createElement(tag);if(text)n.textContent=text;if(cls)n.className=cls;return n}
[].forEach.call(document.querySelectorAll(".mfind"),function(box){
var R=box.getAttribute("data-r"),form=box.querySelector("form"),q=form.querySelector("input"),res=box.querySelector(".mres"),none=box.querySelector(".mnone"),data=null,asked=false,MAX=20;
var tb=box.hasAttribute("data-table")?document.getElementById("tb"):null;
function link(text,url){var a=el("a",text);a.href=R+url;return a}
function card(m){var c=el("div","","mcard"),h=el("p"),ul=el("ul","","plain");h.appendChild(el("b",m.b));h.appendChild(el("span"," "+m.s+(m.a?"・"+m.a:""),"muted small"));c.appendChild(h);
m.i.forEach(function(i){var li=el("li");li.appendChild(el("span",i.t,"badge"));li.appendChild(document.createTextNode(" "));li.appendChild(i.u?link(i.n,i.u):el("span",i.n));
li.appendChild(el("div",i.p?"最安 "+i.p:"今日の出品なし","small"));if(i.q)li.appendChild(el("div","まとめ買いの最安 "+i.q,"small"));ul.appendChild(li)});
c.appendChild(ul);var p=el("p","","small");p.appendChild(link(m.g?m.b+" のページを見る ›":"対応表で見る ›",m.g||m.u));c.appendChild(p);return c}
function near(list,same){var d=el("div","","mnear");d.appendChild(el("p",same?"型番の一部が同じ、ほかの本体":"型番の一部が同じ本体（入力した型番とは別の型番です。使える消耗品が違うことがあります）","small"));
var ul=el("ul","","small");list.slice(0,MAX).forEach(function(m){var li=el("li");li.appendChild(link(m.b,m.g||m.u));li.appendChild(el("span"," "+m.s,"muted"));ul.appendChild(li)});d.appendChild(ul);
if(list.length>MAX)d.appendChild(el("p","ほか "+(list.length-MAX)+" 型番。型番を続けて入れると絞り込めます。","muted small"));return d}
function go(){var v=q.value.trim(),k=key(v);res.textContent="";none.hidden=true;
if(tb)[].forEach.call(tb.querySelectorAll("[data-k]"),function(r){r.hidden=!!k&&rank(r.getAttribute("data-k"),k)<0});
if(!k)return;if(!data){res.appendChild(el("p","読み込み中…","muted small"));return}
var f=find(data,v);f.same.forEach(function(m){res.appendChild(card(m))});
if(!f.same.length&&k.length>1){res.appendChild(el("p","「"+v+"」は、まだ対応表にない型番です。"));none.hidden=f.near.length>0&&k.length<4}
if(f.near.length)res.appendChild(near(f.near,f.same.length>0))}
function load(){if(asked)return;asked=true;fetch(R+"taiou/models.json?v="+box.getAttribute("data-v")).then(function(x){if(!x.ok)throw 0;return x.json()}).then(function(d){data=d;go()})
.catch(function(){asked=false;res.textContent="";res.appendChild(el("p","型番のデータを読み込めませんでした。時間をおいてお試しください。","muted small"))})}
form.hidden=false;q.addEventListener("focus",load);q.addEventListener("input",function(){load();go()});form.addEventListener("submit",function(ev){ev.preventDefault();load();go()});if(q.value){load();go()}
});
})();
"""
