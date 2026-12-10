"""ドルチェ グスト専用カプセルの「1杯あたり」比較

- 対象は JAN コードで固定した公式のカプセル（ネオ専用ポッド・互換品は対象外）
- 1箱の杯数は、ネスレ日本の製品情報（内容量）で確認した値。official=False は公式サイトの一覧に無く、
  商品名の表記（多数の店舗で一致）で確認した値。ブラックは1カプセル＝1杯なので、個数＝杯数
- 「コーヒー（またはココア・抹茶）カプセル＋ミルクカプセル」で1杯になる商品は、個数の半分が杯数
- 出品ごとに「何箱セットか」を商品名から読み取り、名前の数字と箱数・杯数が合わない出品は除外する
"""
import html
import re
import statistics
import time
import unicodedata
import urllib.parse
from datetime import datetime, timedelta

from .common import env

# (JAN, 1箱のカプセル数, 1箱の杯数, 公式サイトで確認済みか)
FLAVORS = [
    # ---- ネスカフェ（ブラック）
    {"id": "rich-blend", "name": "リッチブレンド", "group": "nb", "must": ["リッチ"], "not": [],
     "skus": [("4902201402552", 16, 16, True), ("7613036129466", 30, 30, True), ("4902201438032", 60, 60, True)]},
    {"id": "mocha-blend", "name": "モカブレンド", "group": "nb", "must": ["モカ"], "not": ["ホワイト"],
     "skus": [("4902201441889", 12, 12, True), ("4902201421317", 16, 16, True), ("4902201445627", 30, 30, True),
              ("4902201441841", 60, 60, False)]},
    {"id": "original-blend", "name": "オリジナルブレンド", "group": "nb", "must": ["オリジナルブレンド"], "not": [],
     "skus": [("4902201421300", 16, 16, True)]},
    {"id": "regular-blend", "name": "レギュラーブレンド", "group": "nb", "must": ["レギュラー"], "not": ["カフェインレス", "カフィンレス"],
     "skus": [("4902201070577", 16, 16, True), ("4902201429528", 30, 30, True), ("4902201441858", 60, 60, False)]},
    {"id": "regular-decaf", "name": "レギュラーブレンド カフェインレス", "group": "nb", "must": ["ンレス"], "not": [],
     "skus": [("4902201416191", 16, 16, True)]},
    {"id": "roast-blend", "name": "ローストブレンド", "group": "nb", "must": ["ローストブレンド"], "not": [],
     "skus": [("4902201415507", 16, 16, True)]},
    {"id": "espresso-intenso", "name": "エスプレッソ インテンソ", "group": "nb", "must": ["インテンソ"], "not": [],
     "skus": [("4902201409070", 16, 16, True)]},
    {"id": "morning-xl", "name": "モーニングブレンド XL", "group": "nb", "must": ["モーニング"], "not": ["マイアミ", "ニューヨーク"],
     "skus": [("4902201438025", 16, 16, True), ("4902201443210", 60, 60, False)]},
    {"id": "miami-xl", "name": "マイアミ モーニングブレンド XL", "group": "nb", "must": ["マイアミ"], "not": [],
     "skus": [("4902201441810", 18, 18, True)]},
    {"id": "newyork-xl", "name": "ニューヨーク モーニングブレンド XL", "group": "nb", "must": ["ニューヨーク"], "not": [],
     "skus": [("4902201441827", 18, 18, True)]},
    {"id": "iced-blend", "name": "アイスコーヒーブレンド", "group": "nb", "must": ["アイスコーヒーブレンド"], "not": [],
     "skus": [("4902201444255", 12, 12, True), ("4902201401258", 16, 16, True), ("4902201443203", 60, 60, False)]},
    {"id": "iced-roast-xl", "name": "アイスコーヒーロースト XL", "group": "nb", "must": ["アイスコーヒーロースト"], "not": [],
     "skus": [("4902201440714", 16, 16, True)]},
    # ---- ネスカフェ（ミルク・その他）
    {"id": "cafe-au-lait", "name": "カフェオレ", "group": "nm", "must": ["カフェオレ"], "not": [],
     "skus": [("4902201441902", 12, 12, True), ("4902201418683", 16, 16, True), ("7613036129442", 30, 30, True),
              ("4902201437769", 60, 60, True)]},
    {"id": "flat-white", "name": "フラットホワイト", "group": "nm", "must": ["フラットホワイト"], "not": [],
     "skus": [("4902201427531", 16, 16, True)]},
    {"id": "latte-macchiato", "name": "ラテ マキアート", "group": "nm", "two": True, "must": ["ラテ"], "not": ["キャラメル", "ヘーゼル"],
     "skus": [("4902201070607", 16, 8, True)]},
    {"id": "cappuccino", "name": "カプチーノ", "group": "nm", "two": True, "must": ["カプチーノ"], "not": [],
     "skus": [("4902201070591", 16, 8, True)]},
    {"id": "chococino", "name": "チョコチーノ", "group": "nm", "two": True, "must": ["チョコチーノ"], "not": [],
     "skus": [("4902201078344", 16, 8, True)]},
    {"id": "kitkat", "name": "キットカット", "group": "nm", "must": ["キットカット"], "not": [],
     "skus": [("4902201442497", 16, 16, True)]},
    {"id": "milk-tea", "name": "ミルクティー", "group": "nm", "must": ["ミルクティー"], "not": [],
     "skus": [("4902201427562", 16, 16, True)]},
    # ---- スターバックス（ブラック）
    {"id": "sb-house-blend", "name": "スターバックス ハウス ブレンド", "group": "sb", "must": ["ハウス"], "not": ["ディカフェ"],
     "skus": [("4902201428965", 12, 12, True), ("4902201446235", 30, 30, True), ("4902201431217", 60, 60, True)]},
    {"id": "sb-pike-place", "name": "スターバックス パイク プレイス ロースト", "group": "sb", "must": ["パイク"], "not": [],
     "skus": [("4902201434034", 12, 12, True)]},
    {"id": "sb-light-note", "name": "スターバックス ライトノート ブレンド", "group": "sb", "must": ["ライトノート"], "not": [],
     "skus": [("4902201428958", 12, 12, True)]},
    {"id": "sb-colombia", "name": "スターバックス コロンビア", "group": "sb", "must": ["コロンビア"], "not": [],
     "skus": [("4902201428941", 12, 12, True)]},
    {"id": "sb-iced-americano", "name": "スターバックス アイス アメリカーノ", "group": "sb", "must": ["アメリカーノ"], "not": [],
     "skus": [("4902201436410", 12, 12, True)]},
    {"id": "sb-decaf-house", "name": "スターバックス ディカフェ ハウス ブレンド", "group": "sb", "must": ["ディカフェ"], "not": [],
     "skus": [("4902201445122", 12, 12, True)]},
    # ---- スターバックス（ミルク）
    {"id": "sb-caffe-latte", "name": "スターバックス カフェ ラテ", "group": "sm", "must": ["ラテ"], "not": ["マキアート", "抹茶", "マッチャ", "トフィー"],
     "skus": [("4902201433952", 12, 12, True), ("4902201441865", 60, 60, True)]},
    {"id": "sb-cappuccino", "name": "スターバックス カプチーノ", "group": "sm", "two": True, "must": ["カプチーノ"], "not": [],
     "skus": [("4902201428989", 12, 6, True)]},
    {"id": "sb-latte-macchiato", "name": "スターバックス ラテ マキアート", "group": "sm", "two": True, "must": ["ラテ"], "not": ["キャラメル", "ヘーゼル", "抹茶", "マッチャ"],
     "skus": [("4902201428972", 12, 6, True)]},
    {"id": "sb-caramel-macchiato", "name": "スターバックス キャラメル マキアート", "group": "sm", "two": True, "must": ["キャラメル"], "not": [],
     "skus": [("4902201428996", 12, 6, True)]},
    {"id": "sb-white-mocha", "name": "スターバックス ホワイト モカ", "group": "sm", "two": True, "must": ["ホワイト"], "not": [],
     "skus": [("4902201439886", 12, 6, True)]},
    {"id": "sb-hazelnut", "name": "スターバックス ヘーゼルナッツ マキアート", "group": "sm", "two": True, "must": ["ヘーゼル"], "not": [],
     "skus": [("4902201445115", 12, 6, True)]},
    {"id": "sb-matcha-latte", "name": "スターバックス 抹茶 ラテ", "group": "sm", "two": True, "must": ["抹茶"], "not": [],
     "skus": [("4902201432917", 12, 6, True)]},
]
GROUPS = [("nb", "ネスカフェ（ブラック）"), ("nm", "ネスカフェ（ミルク・その他）"),
          ("sb", "スターバックス（ブラック）"), ("sm", "スターバックス（ミルク）")]
EXCLUDE = ["本体", "コーヒーメーカー", "ジェニオ", "ミニミー", "ピッコロ", "ルミオ", "エクリプス", "選り取り", "選べる",
           "よりどり", "アソート", "詰め合わせ", "詰合せ", "お試し", "バラ", "訳あり", "賞味期限", "中古", "互換カプセル",
           "ネオ専用", "NEO専用", "ポッド", "並行輸入"]
# 味を表す言葉。商品名に「自分以外の味」の言葉があれば、別の味とのセットや取り違えとみなして除外する
FLAVOR_WORDS = ["リッチブレンド", "モカブレンド", "オリジナルブレンド", "レギュラーブレンド", "ローストブレンド", "インテンソ",
                "モーニング", "アイスコーヒーブレンド", "アイスコーヒーロースト", "カフェオレ", "フラットホワイト", "マキアート",
                "カプチーノ", "チョコチーノ", "キットカット", "ミルクティー", "ハウスブレンド", "パイク", "ライトノート",
                "コロンビア", "アメリカーノ", "カフェラテ", "ホワイトモカ", "ヘーゼル", "抹茶", "マッチャ", "トフィー"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS cap_offers (
    offer_code TEXT PRIMARY KEY, flavor TEXT, jan TEXT, name TEXT, url TEXT, image_url TEXT, shop TEXT,
    price INTEGER, boxes INTEGER, cups INTEGER, shipping INTEGER, review_count INTEGER,
    first_seen TEXT, last_seen TEXT
);
CREATE TABLE IF NOT EXISTS cap_daily (
    offer_code TEXT NOT NULL, date TEXT NOT NULL, flavor TEXT, cups INTEGER, min_price INTEGER,
    PRIMARY KEY (offer_code, date)
);
"""


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    return re.sub(r"\s+", "", s).upper()


def parse_boxes(n: str) -> int:
    """正規化済みの商品名から「何箱か」を読む（書かれていなければ1）"""
    m = re.search(r"[×X✕*](\d{1,2})(?:箱|個|セット|ケース|パック)", n)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d{1,2})箱", n)
    if m and int(m.group(1)) > 0:
        return int(m.group(1))
    m = re.search(r"(\d{1,2})個セット|(\d{1,2})セット", n)
    if m:
        return int(m.group(1) or m.group(2))
    m = re.search(r"P(\d{1,2})個", n)
    if m:
        return int(m.group(1))
    return 1


def consistent(n: str, caps: int, cups: int, boxes: int) -> bool:
    """商品名に出てくる個数・杯数が、カタログの値と箱数で説明できるか"""
    allowed = {1, boxes, caps, cups, caps * boxes, cups * boxes}
    for m in re.finditer(r"(\d+)(?:P|杯|個(?!セット))", n):
        if int(m.group(1)) not in allowed:
            return False
    return True


def match_offer(flavor: dict, sku: tuple, raw: dict) -> dict | None:
    jan, caps, cups, _ = sku
    name = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(raw.get("name", "")))).strip()
    n = _norm(name)
    if (raw.get("janCode") or "") != jan or "ドルチェ" not in n:
        return None
    if ("スターバックス" in n or "STARBUCKS" in n) != (flavor["group"] in ("sb", "sm")):
        return None
    if not all(_norm(k) in n for k in flavor["must"]) or any(_norm(k) in n for k in flavor["not"]):
        return None
    if any(_norm(k) in n for k in EXCLUDE):
        return None
    own = _norm(flavor["name"]) + "|" + "|".join(_norm(k) for k in flavor["must"])
    if any(_norm(w) in n and _norm(w) not in own for w in FLAVOR_WORDS):
        return None
    boxes = parse_boxes(n)
    if not 1 <= boxes <= 24 or not consistent(n, caps, cups, boxes):
        return None
    if boxes > 1:  # まとめ売りは、1箱の個数か杯数（または合計）が商品名に書かれているものだけ使う
        stated = {int(m.group(1)) for m in re.finditer(r"(\d+)(?:P|杯|個(?!セット))", n)}
        if not stated & {caps, cups, caps * boxes, cups * boxes} - {1, boxes}:
            return None
    price = int(raw.get("price") or 0)
    if price <= 0:
        return None
    total = cups * boxes
    if not 20 <= price / total <= 400:  # 1杯20円未満・400円超はあり得ないので除外
        return None
    seller = raw.get("seller") or {}
    return {
        "offer_code": f"yahoo:{seller.get('sellerId', '')}:{raw.get('code', '')}",
        "flavor": flavor["id"], "jan": jan, "name": name[:200], "url": raw.get("url", ""),
        "image_url": (raw.get("image") or {}).get("medium", ""), "shop": seller.get("name", ""),
        "price": price, "boxes": boxes, "cups": total,
        "shipping": int((raw.get("shipping") or {}).get("code") or 1),
        "review_count": int((raw.get("review") or {}).get("count") or 0),
    }


def _sane(offers: list[dict], per_box_cups: int) -> list[dict]:
    """1箱あたりの価格が、同じ商品の中央値から大きく外れる出品を除く（箱数の読み違い対策）"""
    if len(offers) < 3:
        return offers
    med = statistics.median(o["price"] * per_box_cups / o["cups"] for o in offers)
    return [o for o in offers if 0.55 * med <= o["price"] * per_box_cups / o["cups"] <= 1.8 * med]


def fetch(con, ts: str, today: str, log=print) -> int:
    from . import yahoo
    con.executescript(SCHEMA)
    appid = env("YAHOO_CLIENT_ID")
    if not appid:
        log("[capsule] YAHOO_CLIENT_ID が未設定のためスキップ")
        return 0
    total = 0
    for fl in FLAVORS:
        for sku in fl["skus"]:
            params = {"appid": appid, "jan_code": sku[0], "results": 50, "sort": "+price",
                      "in_stock": "true", "condition": "new", "image_size": 146}
            if env("YAHOO_VC_AFFILIATE_ID"):
                params["affiliate_type"] = "vc"
                params["affiliate_id"] = env("YAHOO_VC_AFFILIATE_ID")
            hits = None
            for attempt in range(2):
                try:
                    hits = yahoo._request(params).get("hits", [])
                    break
                except yahoo.YahooError as ex:
                    if "429" in str(ex) and attempt == 0:
                        time.sleep(65)  # 短時間の回数制限。少し待って1回だけやり直す
                        continue
                    log(f"  [capsule:{fl['id']}] {sku[0]}: エラー {ex}")
                    break
            time.sleep(2.2)
            if hits is None:
                continue
            found = {}
            for raw in hits:
                o = match_offer(fl, sku, raw)
                if o and o["offer_code"] != "yahoo::":
                    found[o["offer_code"]] = o
            offers = _sane(list(found.values()), sku[2])
            for o in offers:
                con.execute(
                    """INSERT INTO cap_offers (offer_code, flavor, jan, name, url, image_url, shop, price, boxes, cups,
                           shipping, review_count, first_seen, last_seen)
                       VALUES (:offer_code, :flavor, :jan, :name, :url, :image_url, :shop, :price, :boxes, :cups,
                           :shipping, :review_count, :ts, :ts)
                       ON CONFLICT(offer_code) DO UPDATE SET flavor=excluded.flavor, jan=excluded.jan, name=excluded.name,
                           url=excluded.url, image_url=excluded.image_url, shop=excluded.shop, price=excluded.price,
                           boxes=excluded.boxes, cups=excluded.cups, shipping=excluded.shipping,
                           review_count=excluded.review_count, last_seen=excluded.last_seen""", {**o, "ts": ts})
                con.execute(
                    """INSERT INTO cap_daily (offer_code, date, flavor, cups, min_price) VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(offer_code, date) DO UPDATE SET min_price=MIN(cap_daily.min_price, excluded.min_price),
                           cups=excluded.cups""", (o["offer_code"], today, o["flavor"], o["cups"], o["price"]))
            log(f"  [capsule:{fl['id']}] {sku[0]}（{sku[1]}個）: {len(hits)}件中 {len(offers)}件 採用")
            total += len(offers)
    con.commit()
    return total


# ---------------------------------------------------------------- pages
SHIP = {2: ("送料無料", "good"), 3: ("条件付き送料無料", ""), 1: ("送料別", "bad")}


def _current(con, today: str) -> dict:
    """フレーバーごとの現在の出品（各JANの最新取得分のみ。2日以上前のものは使わない）"""
    con.executescript(SCHEMA)
    rows = con.execute("SELECT * FROM cap_offers").fetchall()
    latest = {}
    for r in rows:
        latest[r["jan"]] = max(latest.get(r["jan"], ""), r["last_seen"])
    limit = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=2)).strftime("%Y-%m-%d")
    out: dict = {}
    for r in rows:
        if r["last_seen"] == latest[r["jan"]] and r["last_seen"][:10] >= limit:
            out.setdefault(r["flavor"], []).append({**dict(r), "per_cup": r["price"] / r["cups"]})
    for v in out.values():
        v.sort(key=lambda o: (o["per_cup"], o["price"]))
    return out


def _history(con, fid: str, today: str, days=90) -> list[dict]:
    since = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=days)).strftime("%Y-%m-%d")
    rows = con.execute("SELECT date, MIN(1.0 * min_price / cups) AS v FROM cap_daily WHERE flavor=? AND date>=? "
                       "GROUP BY date ORDER BY date", (fid, since)).fetchall()
    return [{"date": r["date"], "min_price": round(r["v"], 1)} for r in rows]


def _verdict(hist: list[dict]) -> tuple[str, str]:
    if len(hist) < 7:
        return f"記録{len(hist)}日目（7日分たまると、普段の価格と比べます）", ""
    last30 = hist[-30:]
    cur, prev = last30[-1]["min_price"], [h["min_price"] for h in last30[:-1]]
    med = statistics.median(prev)
    if cur < min(prev):
        return "30日の最安値", "good"
    if cur < med * 0.97:
        return f"普段より安い（30日の中央値 {med:.1f}円/杯）", "good"
    if cur > med * 1.03:
        return f"普段より高い（30日の中央値 {med:.1f}円/杯）", "bad"
    return f"普段どおり（30日の中央値 {med:.1f}円/杯）", ""


def _pack_label(fl: dict, caps: int, cups: int) -> str:
    return f"{caps}個入り＝{cups}杯分" + ("（2個で1杯）" if fl.get("two") else "")


DIAGRAM = """<figure class="diagram"><svg viewBox="0 0 680 190" role="img" aria-label="16個入りでも、ブラックは16杯分、カプチーノは8杯分">
<text x="0" y="18" class="t">ブラック（例：リッチブレンド 16個入り）</text>
{row1}
<text x="560" y="54" class="t">→ 16杯分</text>
<text x="0" y="108" class="t">カプチーノなど（例：カプチーノ 16個入り）</text>
{row2}
<text x="560" y="144" class="t">→ 8杯分</text>
<circle cx="10" cy="178" r="7" class="b1"/><text x="22" y="182" class="s">コーヒーのカプセル</text>
<circle cx="170" cy="178" r="7" class="b3"/><text x="182" y="182" class="s">ミルクのカプセル（コーヒーと2個で1杯）</text>
</svg><figcaption>同じ「16個入り」でも、ミルクのカプセルと組み合わせる商品は、杯数が半分になります。</figcaption></figure>"""


def _diagram() -> str:
    row1 = "".join(f'<circle cx="{14 + i * 33}" cy="50" r="12" class="b1"/>' for i in range(16))
    row2 = "".join(f'<circle cx="{14 + i * 33}" cy="140" r="12" class="{"b1" if i % 2 == 0 else "b3"}"/>' for i in range(16))
    return DIAGRAM.format(row1=row1, row2=row2)


def _amazon_url(conf, kw: str) -> str:
    return "https://www.amazon.co.jp/s?" + urllib.parse.urlencode({"k": kw, "tag": conf["site"]["amazon_tag"]})


def _amazon_cta(conf, fl: dict, e) -> str:
    """Amazon で現在の価格を見るボタン（価格は表示しない。規約上、Amazonの価格は記録・比較しない）"""
    if not conf["site"].get("amazon_tag"):
        return ""
    base = "ドルチェグスト " + fl["name"]
    sizes = sorted({c for _, c, _, _ in fl["skus"]})
    size_links = " ".join(
        f'<a href="{e(_amazon_url(conf, f"{base} {c}個"))}" target="_blank" rel="sponsored noopener">{c}個入り</a>' for c in sizes)
    return (f'<div class="amzcta"><a class="amzbtn" href="{e(_amazon_url(conf, base))}" target="_blank" rel="sponsored noopener">'
            f'Amazonで「{e(fl["name"])}」の現在の価格を見る ›</a>'
            + (f'<p class="small">サイズで探す：{size_links}</p>' if len(sizes) > 1 else "")
            + '<p class="muted small">Amazonの価格は、当サイトでは記録・比較していません（上の最安値はYahoo!ショッピングの価格です）。'
              'Amazonでは定期おトク便などで価格が変わることがあるため、購入前に商品ページでご確認ください。</p></div>')


def _amazon_hub(conf, e) -> str:
    if not conf["site"].get("amazon_tag"):
        return ""
    return (f'<div class="amzcta"><a class="amzbtn" href="{e(_amazon_url(conf, "ドルチェグスト カプセル"))}" target="_blank" rel="sponsored noopener">'
            f'Amazonでドルチェ グストのカプセルを見る ›</a>'
            f'<p class="muted small">Amazonの価格は、当サイトでは記録・比較していません。下の表はYahoo!ショッピングの価格です。</p></div>')


def build_pages(con, conf, today: str, updated: str, write) -> list[dict]:
    from .site import chart_svg, e, page, yen
    cur = _current(con, today)
    if not cur:
        return []
    fmap = {f["id"]: f for f in FLAVORS}
    summary = []

    def buy(o, label="販売ページへ"):
        return f'<a class="buy sm" href="{e(o["url"])}" target="_blank" rel="sponsored noopener">{label} ›</a>'

    def ship(o):
        lab, cls = SHIP.get(o["shipping"], SHIP[1])
        return f'<span class="badge {cls}">{lab}</span>'

    for fid, offers in cur.items():
        fl = fmap[fid]
        best = offers[0]
        singles = [o for o in offers if o["boxes"] == 1]
        box = singles[0] if singles else best  # 1箱で買う場合の、1杯あたり最安
        bulk = best if best["boxes"] > 1 and best["per_cup"] < box["per_cup"] else None
        by_total: dict = {}
        for o in offers:
            if o["cups"] not in by_total or o["price"] < by_total[o["cups"]]["price"]:
                by_total[o["cups"]] = o
        small = by_total[min(by_total)]
        free = [o for o in singles if o["shipping"] == 2] or [o for o in offers if o["shipping"] == 2]
        hist = _history(con, fid, today)
        vlabel, vcls = _verdict(hist)
        summary.append({"fl": fl, "best": best, "box": box, "bulk": bulk, "small": small, "n": len(offers),
                        "verdict": (vlabel, vcls)})

        packs = "、".join(_pack_label(fl, c, p) for _, c, p, _ in fl["skus"])

        def line(o):
            return f'{o["per_cup"]:.1f}円/杯（{o["cups"]}杯分 {yen(o["price"])}・{e(o["shop"])}） {ship(o)} {buy(o)}'
        answer = (f'<div class="summary answer"><h2>今日の答え</h2><ul>'
                  f'<li><b>1箱で買うなら、1杯あたり一番安い</b>：{line(box)}</li>'
                  + (f'<li><b>まとめ買い（{bulk["boxes"]}箱）なら</b>：{line(bulk)}</li>' if bulk else "")
                  + (f'<li><b>一番少ない量で買うなら</b>：{small["cups"]}杯分 {yen(small["price"])}（{small["per_cup"]:.1f}円/杯・{e(small["shop"])}） {ship(small)} {buy(small)}</li>'
                     if small is not box else "")
                  + (f'<li><b>送料無料の中で一番安い</b>：{line(free[0])}</li>' if free and free[0] not in (box, bulk) else "")
                  + f'<li><b>今日の価格</b>：<span class="badge {vcls}">{e(vlabel)}</span></li></ul></div>')
        amz = _amazon_cta(conf, fl, e)
        rows_total = "".join(
            f'<tr><td class="num"><b>{c}杯分</b><div class="muted small">{o["boxes"]}箱</div></td><td class="num">{yen(o["price"])}</td>'
            f'<td class="num">{o["per_cup"]:.1f}円</td><td>{e(o["shop"])}<div>{ship(o)}</div></td><td>{buy(o, "見る")}</td></tr>'
            for c, o in sorted(by_total.items()))
        rows_all = "".join(
            f'<tr><td class="rank r{min(i, 4)}">{i}</td><td>{e(o["name"][:70])}<div class="muted small">{e(o["shop"])}</div></td>'
            f'<td class="num">{o["cups"]}杯</td><td class="num">{yen(o["price"])}</td><td class="num"><b>{o["per_cup"]:.1f}円</b></td>'
            f'<td>{ship(o)}</td><td>{buy(o, "見る")}</td></tr>'
            for i, o in enumerate(offers[:25], 1))
        body = f"""<p class="crumb"><a href="../../index.html">トップ</a> › <a href="../index.html">ドルチェ グスト カプセル</a></p>
<h1>ドルチェ グスト {e(fl["name"])} の最安値（1杯あたり）</h1>
<p>ネスカフェ ドルチェ グスト専用カプセル「{e(fl["name"])}」を、<b>1杯あたりの価格</b>で比べています。1箱の中身：<b>{e(packs)}</b>。</p>
{answer}
{amz}
<h2>買う量ごとの最安</h2>
<div class="tablewrap"><table class="list"><thead><tr><th>量</th><th>価格</th><th>1杯あたり</th><th>ショップ</th><th></th></tr></thead><tbody>{rows_total}</tbody></table></div>
<h2>1杯あたりの最安値の推移</h2>
{chart_svg(hist, dec=1)}
<h2>すべての出品（1杯あたりが安い順）</h2>
<div class="tablewrap"><table class="list"><thead><tr><th class="rank">順位</th><th>商品</th><th>杯数</th><th>価格</th><th>1杯あたり</th><th>送料</th><th></th></tr></thead><tbody>{rows_all}</tbody></table></div>
{amz}
<p class="muted small">※ 価格はYahoo!ショッピングの公開情報から自動で取得したものです（取得時点：{e(updated)}）。「送料別」の店舗は、送料を足すと順位が変わることがあります。送料・ポイント・クーポンは、販売ページでご確認ください。</p>
<p class="muted small">※ 1箱の杯数は、ネスレ日本の製品情報で確認しています（公式サイトに載っていない大容量品は、商品名の表記で確認）。何箱セットかは商品名から自動で読み取っており、読み取れない出品は除外しています。</p>
<p class="muted small">※ ネスカフェ ドルチェ グスト専用カプセルの比較です。「ドルチェ グスト ネオ」専用のポッドは別の商品なので、含めていません。お使いの機種で使えるかは、ネスレの公式情報でご確認ください。当サイトは、商品を実際に購入・使用していません。</p>"""
        write(f"capsule/{fid}/index.html",
              page(conf, f"ドルチェグスト {fl['name']} 最安値・1杯あたりの価格", body, 2,
                   f"ドルチェグスト専用カプセル「{fl['name']}」の最安値を1杯あたりで比較。1箱なら今日は{box['per_cup']:.1f}円/杯から。"
                   f"何箱買うと安いか、送料無料の最安もわかります。", updated))

    # 一覧ページ
    sections = ""
    for gid, glabel in GROUPS:
        xs = sorted([s for s in summary if s["fl"]["group"] == gid], key=lambda s: s["box"]["per_cup"])
        if not xs:
            continue

        def packs_short(fl):
            return "・".join(str(c) for _, c, _, _ in fl["skus"]) + "個入り" + ("（2個で1杯）" if fl.get("two") else "")
        rows = "".join(
            f'<tr><td class="rank r{min(i, 4)}">{i}</td><td><a href="{s["fl"]["id"]}/index.html">{e(s["fl"]["name"])}</a>'
            f'<div class="muted small">{e(packs_short(s["fl"]))}</div></td>'
            f'<td class="num"><b>{s["box"]["per_cup"]:.1f}円</b><div class="muted small">{s["box"]["cups"]}杯分 {yen(s["box"]["price"])}</div></td>'
            + (f'<td class="num">{s["bulk"]["per_cup"]:.1f}円<div class="muted small">{s["bulk"]["boxes"]}箱 {yen(s["bulk"]["price"])}</div></td>'
               if s["bulk"] else '<td class="num muted">―</td>')
            + f'<td class="num">{yen(s["small"]["price"])}<div class="muted small">{s["small"]["cups"]}杯分</div></td>'
            f'<td class="num">{s["n"]}</td></tr>'
            for i, s in enumerate(xs, 1))
        sections += (f'<h2>{e(glabel)}</h2><div class="tablewrap"><table class="list"><thead><tr><th class="rank">順位</th><th>商品</th>'
                     f'<th>1箱で買う最安<br>（1杯あたり）</th><th>まとめ買いの最安<br>（1杯あたり）</th><th>少量で買う最安</th><th>出品数</th></tr></thead>'
                     f'<tbody>{rows}</tbody></table></div>')
    hub = f"""<p class="crumb"><a href="../index.html">トップ</a></p>
<h1>ドルチェ グスト カプセルの最安値比較（1杯あたり）</h1>
<p>ネスカフェ ドルチェ グスト専用カプセルを、味ごとに<b>1杯あたりの価格</b>で比べています。何箱セットで買うと安いか、少しだけ買うならどこが安いかも、各ページでわかります。</p>
<div class="summary"><b>30秒でわかるポイント</b><ul>
<li>カプチーノ・ラテ マキアートなどは、<b>コーヒーとミルクのカプセル2個で1杯</b>です。同じ16個入りでも8杯分なので、箱の値段だけで比べると間違えます。</li>
<li>まとめ買い（30杯・60杯の大箱や、3箱セット）は1杯あたりが安くなりやすい一方、送料無料かどうかで総額が変わります。</li>
<li>このページの「1杯あたり」は、杯数で割った価格です。送料・ポイントは含みません。</li></ul></div>
{_diagram()}
{_amazon_hub(conf, e)}
{sections}
{_amazon_hub(conf, e)}
<p class="muted small">※ 価格はYahoo!ショッピングの公開情報から自動で取得しています（取得時点：{e(updated)}）。1箱の杯数は、ネスレ日本の製品情報で確認しています。「ドルチェ グスト ネオ」専用のポッドは含めていません。当サイトは、商品を実際に購入・使用していません。</p>"""
    write("capsule/index.html",
          page(conf, "ドルチェグスト カプセル最安値比較（1杯あたり）", hub, 1,
               "ドルチェグスト専用カプセルの最安値を、味ごとに1杯あたりで比較。カプチーノは16個で8杯分など、杯数をそろえて比べられます。", updated))
    return summary
