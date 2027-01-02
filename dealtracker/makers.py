"""メーカー別のページ（/maker/<メーカー>/）と、その一覧（/maker/）。BACKLOG 0next(3)

メーカーの判定は、カタログ一覧の「同じメーカーのほかの商品」と同じ（capsules._maker_of：ラベルの社名と銘柄→社名の表）。
今日のデータがあるカタログが MIN_CATALOGS 以上のメーカーだけページを作る。カタログは config の groups の
中分類（sections）・まとまり（subs）ごとに、一覧と同じカード（site._catalog_card）で並べる。新しい見た目は作らない
"""
import re
from html import escape as e
from pathlib import Path

from . import capsules

DIR = "maker"
MIN_CATALOGS = 3
TOP_N = 3  # 見出しのすぐ下に出す、出品の多いシリーズの数
TITLE_MIN = 25  # これより短い title には「を単位あたりで比較」を足す（site_check の TITLE_MIN と同じ）
TITLE_LEN = 32  # メーカーのページの title の字数の目安（末尾の「 | プライスログ」を足して 40 字前後）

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
        "タイガー": "tiger", "山善": "yamazen", "ティファール": "tfal", "マクセル": "maxell",
        "三菱電機": "mitsubishi", "エプソン": "epson", "キヤノン": "canon", "ブラザー": "brother", "ダイニチ": "dainichi",
        "白十字": "hakujuji", "レック": "lec", "ロッテ": "lotte", "王子ネピア": "nepia", "クレハ": "kureha",
        "オカモト": "okamoto", "東洋アルミ": "toyo-aluminium", "マルサンアイ": "marusanai", "アイロボット": "irobot",
        "辰馬本家酒造": "hakushika", "三和酒類": "sanwa-shurui", "眞露": "jinro", "菊正宗酒造": "kikumasamune",
        "霧島酒造": "kirishima", "黄桜": "kizakura", "メルシャン": "mercian", "日本盛": "nihonsakari",
        "オリオンビール": "orion", "沢の鶴": "sawanotsuru", "雲海酒造": "unkai", "ヤッホーブルーイング": "yoho",
        "日本ペットフード": "npf", "味の素AGF": "agf", "サンヨー食品": "sanyo-foods", "ライオンペット": "lion-pet"}
# MIN_CATALOGS より少なくてもページを残すメーカー（サッポロ一番をサンヨー食品に分けて 2 シリーズになったサッポロ。
# URL /maker/sapporo/ を消さないため。ほかのメーカーには広げない）
KEEP_MIN = {"サッポロ": 2}
# 親会社のページの下に置く、グループ会社のページへのリンク（親会社 → [グループ会社]）
GROUP = {"ライオン": ["ライオンペット"]}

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
    return {mk: cs for mk, cs in out.items() if len(cs) >= KEEP_MIN.get(mk, MIN_CATALOGS)}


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
    """名前を「・」でつなぎ、room 字に収まるものだけ（収まらない名前は飛ばして次を試し、飛ばしたら「など」）。
    長い名前（「充実野菜・理想のトマト」など）が 2 番目にあっても、後ろの短い名前で title が短くなりすぎないように"""
    out, cut = [], False
    for n in names:
        if any(n in x or x in n for x in out):   # 「ガム」と「ガム・ソフトピック」のように重なる名前は並べない
            continue
        if len("・".join(out + [n])) + 2 > room:
            cut = True
            continue
        out.append(n)
    return ("・".join(out) + ("など" if cut else "")) if out else ""


def _guides(cs: list) -> list:
    """[(ガイドのフォルダ名, 題名の前半)]。articles/*.html のうち、このメーカーのカタログのページ（../../<dir>/）へリンクしているガイドだけ"""
    dirs = {c.get("dir") or c["id"] for c in cs}
    out = []
    for f in sorted((Path(__file__).resolve().parent.parent / "articles").glob("*.html")):
        raw = f.read_text(encoding="utf-8")
        mt = re.search(r"<!--\s*title:\s*(.*?)\s*-->", raw)
        if mt and dirs & set(re.findall(r'href="\.\./\.\./([^/"#]+)/', raw)):
            out.append((f.stem, mt.group(1).split("｜")[0]))
    return out


_GENERIC = ("ワイン", "焼酎", "ジュース", "袋麺", "缶", "パウチ", "カップ", "パック", "ペットボトル")
# 括弧の外にあっても銘柄ではない、種類の語。外がこれなら括弧の中（「スプレー（8x4）」→「8x4」、「ドッグフード（愛犬元気 パックン）」→
# 「愛犬元気 パックン」）、括弧が無ければカタログの card_title の括弧の中の最初の名前（「炭酸水」→「ウィルキンソン」）を使う
_NOT_BRAND = ("スプレー", "ロールオン", "ドッグフード", "キャットフード", "歯ブラシ", "衣類の防虫剤", "ツナ缶", "歯みがき粉",
              "使いすてカイロ", "炭酸水", "サイダー", "猫砂", "脱臭剤", "トイレ用洗剤", "電動歯ブラシの本体",
              "電動歯ブラシの替えブラシ", "口腔洗浄器の本体", "口腔洗浄器の替えノズル", "メンズシェーバーの本体", "部分洗い剤", "吸水パッド",
              "ペットの布製品用 洗剤・柔軟剤")
# 括弧の中にあっても銘柄ではない、種類・用途の語（「ルックプラス くん煙剤（おふろの防カビ・トイレ）」は外の名前）
_NOT_BRAND_IN = ("固形", "おふろの防カビ・トイレ", "エリそで用")


_QTY = re.compile(r"\d+(?:\.\d+)?(?:g|kg|ml|mL|L|枚|個|本|種|年|入|コ|袋|回|日|包)")
_SIZE = re.compile(r"(?:つめかえ)?\d+(?:\.\d+)?(?:g|kg|ml|mL|L|食パック)|分包")  # 銘柄の後ろに付いた容量・食数・包装の語（空白で区切られたもの）
_SIZE_TAIL = re.compile(r"(?<=）)\d+(?:\.\d+)?(?:g|kg|ml|mL|L)$")  # 括弧の後ろにくっついた容量（「Sawaday+（サワデープラス）70mL」）
# 銘柄の後ろに空白で続く、形・詰め替え・置き場所・容器の語（「キュキュット CLEAR泡スプレー」「キュキュット ジェル・粉末」→「キュキュット」、
# 「消臭力 玄関・リビング用」「消臭力 トイレ用スプレー」→「消臭力」、「マルちゃん正麺 カップ」→「マルちゃん正麺」）。同じ銘柄の形違いのシリーズが
# title・description に何度も並ばず、「玄関・リビング用」が銘柄の区切りの「・」と見分けられなくなることもないように。後ろから外し、最初の語は残す
_FORM = re.compile(r"(?:.*(?:用|用以外|タイプ|スプレー|ボトル|缶|缶コーヒー|カップ|つめかえ|スティック|インスタントコーヒー)"
                   r"|(?:泡|ジェル|粉末|ミスト|ローション|ゲル)(?:・(?:泡|ジェル|粉末|ミスト|ローション|ゲル))*)")


def _clean(mk: str, s: str) -> str:
    """括弧の中の名前から、社名・容量や入数の語・「など」を外す（「花王 ピュオーラ・クリアクリーン」→「ピュオーラ・クリアクリーン」、
    「銀のスプーン 3種の素材」→「銀のスプーン」）"""
    s = re.sub(r"など$", "", s.strip())
    items = [" ".join(w for w in it.split() if w != mk and not _QTY.match(w) and w != "純正") for it in s.split("・")]
    return "・".join(it for it in items if it)


def _brand(mk: str, name: str, card: str = "") -> str:
    """カタログの hub_name から、title・description に出す銘柄の名前。「シャンプー（エッセンシャル）」→「エッセンシャル」、
    「アルパカ（チリワイン）」→「アルパカ」、「キリン 氷結」→「氷結」、「スプレー（8x4）」→「8x4」。括弧の中が社名や種類の語なら外の名前を使う
    （外が種類の語 _NOT_BRAND なら中から社名・容量を外したもの）。hub_name が種類の語だけなら card_title の括弧の中の最初の名前"""
    m = re.fullmatch(r"(.+?)（(.+)）", name)
    if m:
        out, ins = m.groups()
        if ins in _NOT_BRAND_IN:
            name = out
        elif out in _NOT_BRAND:
            name = _clean(mk, ins) or out
        else:
            name = out if (mk in ins or ins in mk or "など" in ins or re.search(r"\d", ins)
                           or any(w in ins for w in _GENERIC)) else ins
    elif name in _NOT_BRAND:
        mc = re.fullmatch(r".+?（(.+)）", card)
        first = re.split(r"[・、]", mc.group(1))[0] if mc else ""
        name = _clean(mk, first) or name
    for p in (f"{mk}の", f"{mk} "):
        if name.startswith(p) and len(name) > len(p):
            name = name[len(p):]
    name = _SIZE_TAIL.sub("", name.strip())
    # 容量・食数・包装の語は銘柄ではない（「バスクリン 360g」→「バスクリン」、「しょうゆ 1L・500ml」→「しょうゆ」、
    # 「きき湯 30g 分包」→「きき湯」）。同じ銘柄の容量違いのシリーズが title に 2 回並ばないように
    items = [" ".join(w for w in it.split() if not _SIZE.fullmatch(w)) for it in name.split("・")]
    name = "・".join(it for it in items if it) or name
    ws = name.split()
    while len(ws) > 1 and _FORM.fullmatch(ws[-1]):
        ws.pop()
    name = " ".join(ws)
    # 「液体ブルーレットおくだけ・同 アロマ」の「同 …」（前と同じ銘柄の別の種類）は銘柄に数えない
    name = re.sub(r"・同(?: .*)?$", "", name)
    return "" if name in _NOT_BRAND else name


def _dedup(brands: list) -> list:
    """前に出た銘柄の下位の名前（「ガム」がある時の「ガム・プラス」「ガム・ソフトピック」、「チャルメラ」がある時の「チャルメラカップ」。前後は問わない）を外す。
    「ビオレ」と「ビオレu」のように、続きが形の語でないものは別の銘柄として残す"""
    def sub(b, a):
        return len(b) > len(a) and b.startswith(a) and (b[len(a)] in " ・" or bool(_FORM.fullmatch(b[len(a):])))
    return list(dict.fromkeys(b for b in brands if not any(sub(b, a) for a in brands)))


PEERS = 5  # 「同じ種類の商品があるメーカー」に、重なりの大きい順に選ぶメーカーの数（選ばれた側にも選んだ側を載せるので、これより多くなることがある）


def _peers(conf, makers: dict) -> dict:
    """{メーカー: [(ほかのメーカー, 重なる種類の名前のリスト)]}。種類は config のまとまり（subs。入らないものは中分類か大分類）。
    重なりは、両方にシリーズがある種類ごとの少ないほうのシリーズ数の合計。各メーカーが重なりの大きい PEERS 社を選び、
    選ばれた側にも選んだ側を載せる（小さいメーカーのページにも、ほかのメーカーのページからのリンクが入るように）"""
    names, cnt = {}, {}
    for mk, cs in makers.items():
        cnt[mk] = {}
        for g, s, subs in _sections(conf, cs):
            for sid, name, got in subs:
                k = sid if not sid.endswith("-rest") else sid[:-5]  # まとまりに入らないものは中分類で数える
                names[k] = name if not sid.endswith("-rest") else (s or g)["name"]
                cnt[mk][k] = cnt[mk].get(k, 0) + len(got)
    order = list(names)  # config の順ではなく最初に出た順。表示は重なりの大きい種類から
    score = {}
    for a in makers:
        for b in makers:
            if a < b:
                sh = {k: min(cnt[a][k], cnt[b][k]) for k in cnt[a].keys() & cnt[b].keys()}
                if sh:
                    score[(a, b)] = score[(b, a)] = sh
    pick: dict = {mk: set() for mk in makers}
    for a in makers:
        cand = sorted((b for b in makers if (a, b) in score), key=lambda b: (-sum(score[(a, b)].values()), -len(makers[b]), b))
        for b in cand[:PEERS]:
            pick[a].add(b)
            pick[b].add(a)
    out = {}
    for a, bs in pick.items():
        rows = sorted(bs, key=lambda b: (-sum(score[(a, b)].values()), -len(makers[b]), b))
        out[a] = [(b, [names[k] for k in sorted(score[(a, b)], key=lambda k: (-score[(a, b)][k], order.index(k)))]) for b in rows]
    return out


def _kinds(conf, cs: list) -> dict:
    """{種類のキー: 種類の名前}（_peers と同じ数え方。まとまりに入らないものは中分類か大分類）。ページの並び順"""
    kinds = {}
    for g, s, subs in _sections(conf, cs):
        for sid, name, _ in subs:
            k = sid[:-5] if sid.endswith("-rest") else sid
            kinds.setdefault(k, name if not sid.endswith("-rest") else (s or g)["name"])
    return kinds


def _others(conf, cs: list, caps_by_id: dict, makers: dict, skip=(), cap: int = 0) -> list:
    """[(メーカー, 種類の名前, カタログ)]：cs と同じ種類（_peers と同じ数え方）の、メーカーのページが無いメーカーのシリーズ（データがあるもの）。
    お酒かどうかが cs と違うシリーズは入れない。skip の種類は入れない。cap があれば種類ごとに出品の多い cap 個まで。種類の順（ページの並び）→メーカー名の順"""
    alc = any(c.get("alcohol") for c in cs)
    kinds = {k: v for k, v in _kinds(conf, cs).items() if k not in skip}
    rest = [c for c in capsules.load_catalogs(conf) if c["id"] in caps_by_id and bool(c.get("alcohol")) == alc
            and (mk := capsules._maker_of(c)) and mk not in makers]
    got_by = {}
    for g, s, subs in _sections(conf, rest):
        for sid, name, got in subs:
            k = sid[:-5] if sid.endswith("-rest") else sid
            if k in kinds:
                got_by.setdefault(k, []).extend(got)
    out = []
    for k, got in got_by.items():
        if cap:
            got = sorted(got, key=lambda c: (-sum(x["n"] for x in caps_by_id[c["id"]]), c["id"]))[:cap]
        out += [(list(kinds).index(k), capsules._maker_of(c), c["id"], kinds[k], c) for c in got]
    return [(mk, name, c) for _, mk, _, name, c in sorted(out, key=lambda x: x[:3])]


OTHERS_CAP = 3  # ページのあるメーカーと重ならない種類に足す、ページの無いメーカーのシリーズの数（種類ごと）


def _item_list(conf, name: str, rows: list):
    """ページに並べた順の ItemList（JSON-LD）。rows は [(ルートからのパス "kao/" など, 名前)]。URL と名前だけ（価格・評価は付けない）。2 つ未満なら付けない"""
    base = conf["site"].get("base_url", "").rstrip("/")
    rows = list(dict(rows).items())
    if not base or len(rows) < 2:
        return None
    return {"@context": "https://schema.org", "@type": "ItemList", "name": name, "numberOfItems": len(rows),
            "itemListElement": [{"@type": "ListItem", "position": i, "url": f"{base}/{u}", "name": n} for i, (u, n) in enumerate(rows, 1)]}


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
    peers = _peers(conf, makers)
    kinds_of = {mk: _kinds(conf, cs) for mk, cs in makers.items()}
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
        # このメーカーのシリーズが入っているメーカー横断の比較ページ（config の cross_pages。作られたものだけ）
        mine = {c["id"] for c in cs}
        crs = [x for x in conf.get("cross_pages", []) if not x.get("_off") and mine & set(x["catalogs"])]
        cross = ('<h2 id="cross">ほかのメーカーと比べる</h2><ul class="sibs">'
                 + "".join(f'<li><a href="{pre}{e(x["id"])}/index.html">{e(x.get("label") or x["title"])}</a></li>' for x in crs)
                 + '</ul>') if crs else ""
        gds = _guides(cs)
        guides = ('<h2 id="guides">選び方ガイド</h2><ul class="sibs">'
                  + "".join(f'<li><a href="{pre}guide/{e(g)}/index.html">{e(t)}</a></li>' for g, t in gds) + '</ul>') if gds else ""
        # 同じ種類（まとまり）のシリーズがあるほかのメーカーのページ（一覧と同じ並べ方。重なる種類を 2 つまで添える）
        pr = peers.get(mk, [])
        # ページのあるほかのメーカーと重ならない種類（パナソニックの電気シェーバーなど）は、ページの無いメーカーのシリーズを種類ごとに OTHERS_CAP まで足す
        oth = _others(conf, cs, caps_by_id, makers, {k for b in makers if b != mk for k in kinds_of[b]}, OTHERS_CAP) if pr else []
        peer = ('<h2 id="peers">同じ種類の商品があるメーカー</h2><ul class="mxs sibs peers">'
                + "".join(f'<li><a href="../{SLUG[b]}/index.html">{e(b)}<span style="white-space:normal">'
                          f'{e("、".join(ks[:2]) + ("など" if len(ks) > 2 else ""))}</span></a></li>' for b, ks in pr)
                + "".join(f'<li><a href="{pre}{e(c["dir"])}/index.html">{e(b)}<span style="white-space:normal">{e(k)}</span></a></li>'
                          for b, k, c in oth) + '</ul>') if pr else ""
        if not pr:  # ページのあるメーカーに同じ種類が無いとき（象印の電気ケトル）は、ページの無いメーカーの同じ種類のシリーズのページを並べる
            oth = _others(conf, cs, caps_by_id, makers)
            peer = ('<h2 id="peers">同じ種類の商品があるメーカー</h2><ul class="mxs sibs peers">'
                    + "".join(f'<li><a href="{pre}{e(c["dir"])}/index.html">{e(b)}<span style="white-space:normal">{e(k)}</span></a></li>'
                              for b, k, c in oth) + '</ul>') if oth else ""
        # ページの下のほうの節も目次の最後に並べる（シリーズが多いメーカーは、カードの下まで送らないと見えないため）
        ends = [(a, name, []) for a, name, html_ in (("cross", "ほかのメーカーと比べる", cross), ("guides", "選び方ガイド", guides),
                                                    ("peers", "同じ種類の商品があるメーカー", peer)) if html_]
        if len(secs) >= 3:
            toc = fold_toc([(f'{g["id"]}-{s["id"]}' if s else g["id"], (s or g)["name"],
                             [(sid, name) for sid, name, _ in subs] if len(subs) > 1 else [])
                            for g, s, subs in secs] + ends)
        else:
            toc = fold_toc(flat + ends) if len(flat) >= 3 else ""
        # スマホの最初の画面に値段が入るよう、見出しのすぐ下に出品の多いシリーズ TOP_N のきょうの最安（下と同じカード。価格を取った日時つき）。
        # 単位（1杯・1枚・1g など）がシリーズごとに違い、値段どうしは比べられないので「安い順」ではなく出品の多い順に選ぶ
        top = sorted(cs, key=lambda c: (-sum(s["n"] for s in caps_by_id[c["id"]]), c["id"]))[:TOP_N] if n > TOP_N else []
        tops = (f'<p class="runh"><b>出品の多い{len(top)}シリーズのきょうの最安</b><span class="muted small">単位はシリーズごとに違います</span></p>'
                '<div class="clist">' + "".join(_catalog_card(c, caps_by_id[c["id"]], pre) for c in top) + '</div>') if top else ""
        # シリーズが TOP_N 以下のメーカー（マルコメ・P&G など）は上のカードを出さないので、説明と目次をカードの後ろに回して、
        # スマホの最初の画面に 1 枚目のカード（最安の値段と日時）が入るようにする。ページが短いので目次は出さない
        head = f'{tops}<p>{e(lead)}</p>{toc}{parts}' if top else f'{parts}<p>{e(lead)}</p>'
        grp = "".join(f'<p class="kall"><a href="../{SLUG[g]}/index.html">グループ会社の{e(g)}の商品（ペット用品）を見る ›</a></p>'
                      for g in GROUP.get(mk, []) if g in makers)
        body = (f'<h1>{e(mk)}の商品の最安値</h1>{capsules.ALCOHOL_TOP if alc else ""}{head}{cross}{guides}{peer}{grp}'
                + f'<p class="kall"><a href="../index.html">ほかのメーカーを見る ›</a></p>{capsules.ALCOHOL_BOTTOM if alc else ""}'
                + f'<p class="muted small">{e(NOTE.format(updated))}</p>')
        # 検索向け：title・description に、商品数の多いシリーズの名前（銘柄）を入れる（「花王 アタック 最安値」などで探す人向け）
        brands = list(dict.fromkeys(_brand(mk, c.get("hub_name") or "", c.get("card_title") or "")
                                    for c in sorted(cs, key=lambda c: -len(caps_by_id[c["id"]]))))
        brands = _dedup([b for b in brands if b])
        tb = _fit(brands, TITLE_LEN - len(f"{mk}の最安値｜{n}シリーズ比較"))
        title = (f"{mk}の最安値｜{tb}{'' if tb.endswith('など') else 'の'}{n}シリーズ比較" if tb
                 else f"{mk}の商品の最安値一覧｜{n}シリーズを単位あたりで比較")
        if len(title) < TITLE_MIN and tb:  # 社名も銘柄も短いと 20 字ほどになる（「サンスターの最安値｜ガムの6シリーズ比較」）ので、比べ方を足す
            title = title[:-2] + "を単位あたりで比較"
        tail = "シリーズごとに、1個で買うときに単位あたりがいちばん安い商品と今日の最安値を載せています。"
        kinds = _fit(names, 26) if len(names) > 1 else ""
        mid = f"{n}シリーズを{kinds + 'の種類ごとに' if kinds else ''}比較。"
        db = _fit(brands, 120 - len(f"{mk}の{mid}{tail}"))
        desc = f"{mk}の{db}{'' if not db or db.endswith('など') else 'の'}{mid}{tail}"
        # 構造化データ：ページに並べた順のシリーズの一覧（カードと同じリンク先・名前）。お酒のシリーズは入れない
        # （お酒は注意書きのあるお酒のページだけで見せる。ニッカのようにお酒だけのメーカーは 2 つ未満になり ItemList を付けない）
        ld = _item_list(conf, f"{mk}の商品のシリーズ", [(f'{c["dir"]}/', c["card_title"])
                                                    for g, s, subs in secs for *_, got in subs for c in got if not c.get("alcohol")])
        write(f"{DIR}/{slug}/index.html", page(conf, title, body, 2, desc, updated,
                                               [("メーカー別", f"{DIR}/"), (mk, f"{DIR}/{slug}/")], ld=ld))
        rows.append((mk, slug, n, names))
    lis = "".join(f'<li><a href="{slug}/index.html">{e(mk)}<span style="white-space:normal">{n}シリーズ・{e(_fit(names, 30))}</span></a></li>'
                  for mk, slug, n, names in rows)
    body = (f'<h1>メーカー別の最安値</h1><p>{len(rows)}社のメーカーについて、そのメーカーの商品をまとめたページです。'
            f'各ページでは、シリーズごとの今日の最安値（1個で買うときの単位あたりの値段）を種類ごとに並べています。'
            f'比べているシリーズが{MIN_CATALOGS}つ以上あるメーカーを載せています。</p>'
            f'<ul class="mxs sibs peers">{lis}</ul><p class="muted small">{e(NOTE.format(updated))}</p>')
    top = "・".join(mk for mk, *_ in rows[:5])
    write(f"{DIR}/index.html", page(conf, f"メーカー別の最安値｜{'・'.join(mk for mk, *_ in rows[:3])}など{len(rows)}社", body, 1,
                                    f"{top}など{len(rows)}社の商品を、メーカーごとにまとめたページの一覧。各ページでシリーズごとの今日の最安値を種類別に並べています。",
                                    updated, [("メーカー別", f"{DIR}/")],
                                    ld=_item_list(conf, "メーカー別の最安値", [(f"{DIR}/{slug}/", f"{mk}の商品の最安値") for mk, slug, *_ in rows])))
    return [f"{DIR}/"] + [f"{DIR}/{slug}/" for _, slug, _, _ in rows]
