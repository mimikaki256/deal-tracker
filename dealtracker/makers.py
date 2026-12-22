"""メーカー別のページ（/maker/<メーカー>/）と、その一覧（/maker/）。BACKLOG 0next(3)

メーカーの判定は、カタログ一覧の「同じメーカーのほかの商品」と同じ（capsules._maker_of：ラベルの社名と銘柄→社名の表）。
今日のデータがあるカタログが MIN_CATALOGS 以上のメーカーだけページを作る。カタログは config の groups の
中分類（sections）・まとまり（subs）ごとに、一覧と同じカード（site._catalog_card）で並べる。新しい見た目は作らない
"""
from html import escape as e

from . import capsules

DIR = "maker"
MIN_CATALOGS = 3

# メーカー名 → URL のフォルダ名（capsules.MAKERS と BRAND_MAKER の社名すべて）。表に無いメーカーはページを作らない
SLUG = {"小林製薬": "kobayashi", "花王": "kao", "ライオン": "lion", "P&G": "pg", "ユニ・チャーム": "unicharm",
        "エステー": "st", "アース製薬": "earth", "大王製紙": "daio", "日本製紙クレシア": "crecia", "サントリー": "suntory",
        "アサヒ": "asahi", "キリン": "kirin", "サッポロ": "sapporo", "日清食品": "nissin", "サンスター": "sunstar",
        "パナソニック": "panasonic", "いなば": "inaba", "味の素": "ajinomoto", "キッコーマン": "kikkoman", "伊藤園": "itoen",
        "ペットライン": "petline", "ミツカン": "mizkan", "はごろもフーズ": "hagoromo", "UCC": "ucc", "キユーピー": "kewpie",
        "カゴメ": "kagome", "マルコメ": "marukome", "永谷園": "nagatanien", "明星": "myojo", "東洋水産": "toyosuisan",
        "興和": "kowa", "シャープ": "sharp", "旭化成": "asahi-kasei", "アイシア": "aixia", "ネスレ": "nestle",
        "宝酒造": "takara", "ニッカ": "nikka", "デルモンテ": "delmonte", "大塚食品": "otsuka-foods",
        "大塚製薬": "otsuka", "白鶴": "hakutsuru", "大関": "ozeki", "月桂冠": "gekkeikan", "本坊酒造": "hombo",
        "東芝": "toshiba", "ニベア花王": "nivea-kao",
        "日清オイリオ": "nisshin-oillio", "日清製粉ウェルナ": "nisshin-welna", "KINCHO": "kincho", "象印": "zojirushi",
        "タイガー": "tiger", "山善": "yamazen", "ティファール": "tfal", "マクセル": "maxell", "バスクリン": "bathclin",
        "三菱電機": "mitsubishi", "エプソン": "epson", "キヤノン": "canon", "ブラザー": "brother", "ダイニチ": "dainichi",
        "白十字": "hakujuji", "レック": "lec", "ロッテ": "lotte", "王子ネピア": "nepia", "クレハ": "kureha",
        "オカモト": "okamoto", "東洋アルミ": "toyo-aluminium", "マルサンアイ": "marusanai", "アイロボット": "irobot"}

NOTE = "※ 価格はYahoo!ショッピングの公開情報から自動で取得しています（商品ごとに順に取得。このページの更新：{}）。単位あたりの値段に、送料・ポイントは含みません。"


def by_maker(conf) -> dict:
    """{メーカー名: [カタログ, ...]}（今日のデータがあるカタログが MIN_CATALOGS 以上で、URL のフォルダ名があるメーカーだけ）。
    conf["_live"]（site.build が入れる）を使うので、カタログ一覧のリンク（capsules._maker_links）と同じ判定になる"""
    live = conf.get("_live", set())
    out: dict = {}
    for c in capsules.load_catalogs(conf):
        mk = capsules._maker_of(c)
        if mk in SLUG and c["id"] in live:
            out.setdefault(mk, []).append(c)
    return {mk: cs for mk, cs in out.items() if len(cs) >= MIN_CATALOGS}


def path_of(conf, mk: str) -> str:
    """メーカーのページのルートからのパス（"maker/kao/"）。ページを作らないメーカーは空"""
    return f"{DIR}/{SLUG[mk]}/" if mk in by_maker(conf) else ""


def _sections(conf, cs: list) -> list:
    """[(大分類, 中分類 or None, [(まとまりのアンカー, まとまりの名前, [カタログ])])]。config の groups・sections・subs の順。
    どのまとまりにも入らないカタログは、その中分類の最後に「その他」（まとまりが 1 つも無ければ中分類の名前）でまとめる"""
    ids = {c["id"] for c in cs}
    out = []
    for g in conf.get("groups", []):
        secs = g.get("sections") or [None]
        for s in secs:
            mine = [c for c in cs if c["group"] == g["id"] and (s is None or c.get("section") == s["id"])]
            if not mine:
                continue
            subs, used = [], set()
            aid = f'{g["id"]}-{s["id"]}' if s else g["id"]
            for sub in (s or {}).get("subs", []):
                got = sorted([c for c in mine if c["id"] in sub["ids"]], key=lambda c: sub["ids"].index(c["id"]))
                got = [c for c in got if c["id"] not in used]
                used |= {c["id"] for c in got}
                if got:
                    subs.append((f'{aid}-{sub["id"]}', sub["name"], got))
            rest = [c for c in mine if c["id"] not in used and c["id"] in ids]
            if rest:
                subs.append((f"{aid}-rest", "その他" if subs else (s or g)["name"], rest))
            out.append((g, s, subs))
    return out


def _fit(names: list, room: int) -> str:
    """名前を「・」でつなぎ、room 字に収まるところまで（収まらない分は「など」）"""
    out = []
    for n in names:
        if len("・".join(out + [n])) + 2 > room:
            return "・".join(out) + "など" if out else ""
        out.append(n)
    return "・".join(out)


def build(conf, catalogs: list, write, updated: str) -> list[str]:
    """メーカーごとのページと一覧ページを書き出し、サイトマップ用の URL（"maker/", "maker/kao/" ...）を返す。
    catalogs は site.build の [(カタログ, 商品ごとのまとめ)]（データがあるものだけ）"""
    from .site import _catalog_card, fold_toc, page  # site が makers を呼ぶので、ここで読み込む
    caps_by_id = {cg["id"]: caps for cg, caps in catalogs}
    makers = {mk: [c for c in cs if c["id"] in caps_by_id] for mk, cs in by_maker(conf).items()}
    makers = {mk: cs for mk, cs in makers.items() if cs}
    if not makers:
        return []
    pre = "../../"
    rows = []
    for mk, cs in sorted(makers.items(), key=lambda x: -len(x[1])):
        slug = SLUG[mk]
        secs = _sections(conf, cs)
        names = list(dict.fromkeys((s or g)["name"] for g, s, _ in secs))
        n = len(cs)
        alc = any(c.get("alcohol") for c in cs)
        parts = ""
        for g, s, subs in secs:
            head = (s or g)["name"]
            aid = f'{g["id"]}-{s["id"]}' if s else g["id"]
            parts += f'<h2 id="{e(aid)}">{e(head)} <span class="muted small">{sum(len(x) for *_, x in subs)}種類</span></h2>'
            for sid, name, got in subs:
                if len(subs) > 1:
                    parts += f'<h3 class="subh" id="{e(sid)}">{e(name)} <span class="muted small">{len(got)}種類</span></h3>'
                parts += '<div class="clist">' + "".join(_catalog_card(c, caps_by_id[c["id"]], pre) for c in got) + '</div>'
        lead = (f"{mk}の商品{n}シリーズを、種類ごとに並べています。カードの値段は、シリーズの中で1個（1箱・1袋など）で買うときに"
                f"単位あたりがいちばん安い商品の、今日の最安値です。")
        # まとまりが 2 つ以上ある中分類は、目次の行をたたんで中にまとまりへのリンクを並べる（花王のようにシリーズが多いメーカー向け）
        # 中分類が 3 つ未満でも、まとまりが 3 つ以上あれば（花王は 63 シリーズが日用品の 1 つに入る）、まとまりを目次にする
        flat = [x for g, s, subs in secs
                for x in ([(sid, name, []) for sid, name, _ in subs] if len(subs) > 1
                          else [(f'{g["id"]}-{s["id"]}' if s else g["id"], (s or g)["name"], [])])]
        if len(secs) >= 3:
            toc = fold_toc([(f'{g["id"]}-{s["id"]}' if s else g["id"], (s or g)["name"],
                             [(sid, name) for sid, name, _ in subs] if len(subs) > 1 else [])
                            for g, s, subs in secs])
        else:
            toc = fold_toc(flat) if len(flat) >= 3 else ""
        body = (f'<h1>{e(mk)}の商品の最安値</h1>{capsules.ALCOHOL_TOP if alc else ""}<p>{e(lead)}</p>{toc}{parts}'
                + f'<p class="kall"><a href="../index.html">ほかのメーカーを見る ›</a></p>{capsules.ALCOHOL_BOTTOM if alc else ""}'
                + f'<p class="muted small">{e(NOTE.format(updated))}</p>')
        title = f"{mk}の商品の最安値一覧｜{n}シリーズを単位あたりの値段で比較"
        head_ = f"{mk}の"
        tail = f"{n}シリーズの今日の最安値。シリーズごとに、1個で買うときに単位あたりがいちばん安い商品と値段を並べています。"
        kinds = _fit(names, 120 - len(head_ + tail) - 1)
        desc = f"{head_}{kinds + '、' if kinds else ''}{tail}"
        write(f"{DIR}/{slug}/index.html", page(conf, title, body, 2, desc, updated,
                                               [("メーカー別", f"{DIR}/"), (mk, f"{DIR}/{slug}/")]))
        rows.append((mk, slug, n, names))
    lis = "".join(f'<li><a href="{slug}/index.html">{e(mk)}<span style="white-space:normal">{n}シリーズ・{e(_fit(names, 30))}</span></a></li>'
                  for mk, slug, n, names in rows)
    body = (f'<h1>メーカー別の最安値</h1><p>{len(rows)}社のメーカーについて、そのメーカーの商品をまとめたページです。'
            f'各ページでは、シリーズごとの今日の最安値（1個で買うときの単位あたりの値段）を種類ごとに並べています。'
            f'比べているシリーズが{MIN_CATALOGS}つ以上あるメーカーを載せています。</p>'
            f'<ul class="mxs sibs peers">{lis}</ul><p class="muted small">{e(NOTE.format(updated))}</p>')
    top = "・".join(mk for mk, *_ in rows[:5])
    write(f"{DIR}/index.html", page(conf, f"メーカー別の最安値｜{top}など{len(rows)}社", body, 1,
                                    f"{top}など{len(rows)}社の商品を、メーカーごとにまとめたページの一覧。各ページでシリーズごとの今日の最安値を種類別に並べています。",
                                    updated, [("メーカー別", f"{DIR}/")]))
    return [f"{DIR}/"] + [f"{DIR}/{slug}/" for _, slug, _, _ in rows]
