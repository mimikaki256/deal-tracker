"""カタログ型の「1杯あたり・1本あたり」比較（JAN コードで商品を固定する）

- 商品群・JAN・1パックの数量・単位・ページの文言は catalogs/<id>.json に書く（このファイルはエンジンのみ）
- 1パックの数量は、メーカーの製品情報で確認した値。official=false は公式サイトの一覧に無く、
  商品名の表記（多数の店舗で一致）で確認した値
- 出品ごとに「何パックセットか」を商品名から読み取り、名前の数字とパック数・数量が合わない出品は除外する

catalogs/<id>.json の主な項目
  id, enabled, dir（URL のフォルダ名）, unit（杯・本など）, count_word（個など）, pack_word（箱・袋など）,
  require_all（商品名に必ず含む言葉）, qty_regex（商品名の数量表記）, pack_regex（何パックセットかの表記。
  正規表現のリスト。省略時は箱・個・セット等）, qty_rewrite（[正規表現, 置換] のリスト。pack_regex の前に
  正規化済みの商品名へ適用し、「14G×20P」のような中身の表記を「14G20本」にそろえる。3つ目に "mul" を書くと
  置換文字列の {p} が捕まえた数の積になる：「4種×10本」→「40本」）, max_packs（1 にすると、家電の本体のように 1 つずつ買う物として、
  まとめ買い・買う量ごとの欄と文を出さない＝_single）, unit_price_range,
  groups（id, label, require_any / forbid, pack_word＝その見出しの商品だけ「1袋・1箱」の数え方を変える、item_notes＝その見出しの商品ページだけ text.item_notes の代わりに出す注記、note＝一覧ページのその見出しの表の下に出す注記）,
  exclude, expiry_min_days（指定すると、商品名に期限の表記がある出品は、その日付が今日から N 日以上先と
  読めるものだけ使う。見切り販売の除外用。指定しなくても、期限の日付が 30 日以内か過去とはっきり読める出品は外す＝expiry_soon）, flavor_words, items（id, name, group, note, must, not,
  amazon_name＝Amazon の検索語・ボタンに使う名前（省略時は name）,
  old_model＝メーカーが旧型（従来品など）と書いている商品との組。新型の側に {id＝旧型の商品 id, source＝そう書いてある公式ページの URL,
  note＝一緒に出す事実（発売時期など。省略可）} を書くと、今日の価格の差を一覧と両方の商品ページに出す（_old_model_html）,
  sets_are_packs＝1個入りしか無い品番で「N個セット」を N 箱のまとめ売りと読む,
  jan_packs＝入り数が 2 種類以上あるカタログで、入り数の表記が無い「徳用×5個」「4個セット…10組」を N 箱のまとめ売りと読む品番に書く。
  値は、その入り数の品だとわかる語のリスト（例：40枚入りなら ["徳用", "20組"]）。どれかが商品名にあり、個数の表記が 1 通りのときだけ読む（_jan_packs）,
  name_strip（カタログ）＝正規化済みの商品名から判定の前に取り除く正規表現のリスト（店が後ろに並べる検索用の語。数量の表記を含まないものだけ）,
  one_size（カタログ）＝全品が同じ入り数（ドリップポッドは全品 12杯）のとき true。1箱の数量を書かない「3箱」も 3 箱と読む,
  loose_single（カタログ）＝loose で、本数・ケース・セットの表記がどこにも無い出品を 1 本売りと読む（_loose_single）,
  case_only（カタログ）＝loose で、本数を書かない「350ml×2ケース」を N × この数の本数と読む（350・500ml 缶のお酒だけ。24）,
  case_total（カタログ）＝「【ケース販売】…25m×72ロール」「8ロール入 1セット(16ロール入り)」のように合計の数だけの出品を、合計 ÷ 入り数のパック数と読む（トイレットペーパー）,
  unit_price_range＝その品番だけカタログの unit_price_range の代わりに使う範囲,
  ml（カタログか item）＝unit 1つ（1本）の中身の量。書くと「1本あたり」の単価の下に「100mLあたり」を小さく並べる（表示だけ。並び順・判定には使わない）,
  months＝1単位（カートリッジ1個など）を使える月数の目安（months_text があれば表示はそれ。例：「4週間」）。カタログに month_label があると「1か月あたり」も出す,
  calc（カタログ）＝一覧ページの「1か月の費用」の計算機 {label, default, step, max}。1日の量 × 30日 × 今日の1単位あたりの最安,
  skus: jan, count, units, official, note＝その JAN だけの注記,
  loose＝1本ごとの JAN（count=1, units=1本の量）。出品ごとの合計本数を商品名の「6本×2ケース」「48本」などから読む。
  case_sizes＝1ケースの本数の候補（「48本(2ケース)」が合計か1ケースの本数かの判別だけに使う）),
  loose_units（カタログ）＝loose の本数として数える単位を足す（例 ["袋", "パック"]。いつも数えるのは 本・個・缶）, text（ページの文言。{name} {packs} {per} {updated} を置き換える）
"""
import functools
import html
import json
import math
import os
import re
import statistics
import time
import unicodedata
import urllib.parse
from datetime import datetime, timedelta

from .common import ROOT, env, rakuten_link, shop_html
from . import recall as recallm

CATALOG_DIR = ROOT / "catalogs"

SCHEMA = """
CREATE TABLE IF NOT EXISTS cap_offers (
    offer_code TEXT PRIMARY KEY, flavor TEXT, jan TEXT, name TEXT, url TEXT, image_url TEXT, shop TEXT,
    price INTEGER, boxes INTEGER, cups INTEGER, shipping INTEGER, review_count INTEGER,
    first_seen TEXT, last_seen TEXT
);
CREATE TABLE IF NOT EXISTS cap_fetch (
    catalog TEXT NOT NULL, jan TEXT NOT NULL, last_try TEXT, last_ok TEXT, hits INTEGER,
    PRIMARY KEY (catalog, jan)
);
"""

# 比較から外れた出品の記録（JAN ごとに最新の取得分だけを置き換える。日ごとにはためない。サイトの表示には使わない）。
# pack・qty・loose＝数量が読めずに外れた件数（MISS_WHY）、excluded＝除外語の件数、other＝そのほかの理由の件数、
# names＝数量が読めずに外れた出品の [区分, 価格, 商品名] を MISS_NAMES 件まで（JSON）。見るのは scripts/miss_report.py
MISS_SCHEMA = """
CREATE TABLE IF NOT EXISTS cap_miss (
    catalog TEXT NOT NULL, jan TEXT NOT NULL, ts TEXT, pack INTEGER, qty INTEGER, loose INTEGER,
    excluded INTEGER, other INTEGER, names TEXT,
    PRIMARY KEY (catalog, jan)
) WITHOUT ROWID
"""
MISS_WHY = {"まとめ売りで1パックの数量の表記なし": "pack", "セット数が範囲外・数量の表記が合わない": "qty", "本数を読めない": "loose"}
MISS_NAMES = 3       # 1 JAN で名前を残す件数
MISS_NAME_LEN = 90   # 名前の長さ（文字）


def _pc(v):
    """単位あたりの価格の表示。100円以上はカンマ付きの整数（1Lあたりなど）、それ未満は小数1桁。"""
    return f"{v:,.0f}" if v >= 100 else f"{v:.1f}"


# 出品×日の最安。1 日に十数万行増えるので、出品コードとカタログ・商品の名前は番号にして小さくしている（BACKLOG 7aj）。
#   offer＝cap_offers.id、series＝cap_series.id（カタログ・商品の組。出品の商品が後で変わっても、その日の記録は変わらない）
COMPACT_SCHEMA = """
CREATE UNIQUE INDEX IF NOT EXISTS idx_cap_offers_id ON cap_offers(id);
CREATE TABLE IF NOT EXISTS cap_series (
    id INTEGER PRIMARY KEY, catalog TEXT NOT NULL, flavor TEXT NOT NULL, UNIQUE (catalog, flavor)
);
CREATE TABLE IF NOT EXISTS cap_daily (
    offer INTEGER NOT NULL, date TEXT NOT NULL, series INTEGER NOT NULL, cups INTEGER, min_price INTEGER,
    PRIMARY KEY (offer, date)
) WITHOUT ROWID;
"""


def _compact_daily(con) -> None:
    """2026-12-17 より前の形の cap_daily（出品コードとカタログ・商品の名前を毎行に書く）を、番号の形に作り替える。
    全行が同じ中身で移ったことを確かめてから古い表を消す。合わなければ何も変えずに止める"""
    con.commit()
    old = "SELECT offer_code, date, catalog, flavor, cups, min_price FROM cap_daily_old"
    new = ("SELECT o.offer_code, d.date, s.catalog, s.flavor, d.cups, d.min_price FROM cap_daily d "
           "JOIN cap_offers o ON o.id = d.offer JOIN cap_series s ON s.id = d.series")
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute("ALTER TABLE cap_daily RENAME TO cap_daily_old")
        for stmt in COMPACT_SCHEMA.split(";"):
            if stmt.strip():
                con.execute(stmt)
        con.execute("INSERT INTO cap_series (catalog, flavor) SELECT DISTINCT catalog, flavor FROM cap_daily_old ORDER BY 1, 2")
        con.execute("INSERT INTO cap_daily (offer, date, series, cups, min_price) "
                    "SELECT o.id, d.date, s.id, d.cups, d.min_price FROM cap_daily_old d "
                    "JOIN cap_offers o ON o.offer_code = d.offer_code "
                    "JOIN cap_series s ON s.catalog = d.catalog AND s.flavor = d.flavor ORDER BY 1, 2")
        n = [con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("cap_daily_old", "cap_daily")]
        diff = [con.execute(f"SELECT COUNT(*) FROM ({a} EXCEPT {b})").fetchone()[0] for a, b in ((old, new), (new, old))]
        if n[0] != n[1] or any(diff):
            raise RuntimeError(f"cap_daily の作り替えで中身が合いません（行数 {n}・違い {diff}）。DB は元のままです")
        con.execute("DROP TABLE cap_daily_old")
        con.commit()
    except BaseException:
        con.rollback()
        raise
    con.execute("VACUUM")
    print(f"[db] cap_daily を番号の形に作り替え：{n[1]} 行（全行の一致を確認）")


def _schema(con) -> None:
    """テーブルを用意する。古い形の DB は今の形に直す（catalog 列が無い行はドルチェ グスト）"""
    con.executescript(SCHEMA)
    for t in ("cap_offers", "cap_daily"):
        cols = {r[1] for r in con.execute(f"PRAGMA table_info({t})")}
        if cols and "catalog" not in cols and "series" not in cols:
            con.execute(f"ALTER TABLE {t} ADD COLUMN catalog TEXT NOT NULL DEFAULT 'dolce-gusto'")
    if "id" not in {r[1] for r in con.execute("PRAGMA table_info(cap_offers)")}:
        con.execute("ALTER TABLE cap_offers ADD COLUMN id INTEGER")
        con.execute("UPDATE cap_offers SET id = rowid")
    if "offer_code" in {r[1] for r in con.execute("PRAGMA table_info(cap_daily)")}:
        _compact_daily(con)
    else:
        con.executescript(COMPACT_SCHEMA)
    if "sets" not in {r[1] for r in con.execute("PRAGMA table_info(cap_fetch)")}:  # まとめ売りの探し直しまで済んだか
        con.execute("ALTER TABLE cap_fetch ADD COLUMN sets INTEGER NOT NULL DEFAULT 0")
    # sets_at＝まとめ売りの 2 回目の問い合わせを最後にした時刻、sets_new＝そのとき 2 回目だけで見つかって判定に通った出品の数
    # （0 なら、2 回目を省いても採用の結果は同じ。_skip_sets を参照）
    cols = {r[1] for r in con.execute("PRAGMA table_info(cap_fetch)")}
    if "sets_at" not in cols:
        con.execute("ALTER TABLE cap_fetch ADD COLUMN sets_at TEXT")
    if "sets_new" not in cols:
        con.execute("ALTER TABLE cap_fetch ADD COLUMN sets_new INTEGER")
    con.commit()


_LOADED: list[dict] | None = None


def load_catalogs(conf) -> list[dict]:
    """有効なカタログ（catalogs/*.json）をファイル名順に返す（1回だけ読む）"""
    global _LOADED
    if not conf.get("capsules", {}).get("enabled") or not CATALOG_DIR.is_dir():
        return []
    if _LOADED is None:
        _LOADED = [_price_unit(c) for c in (json.loads(f.read_text(encoding="utf-8")) for f in sorted(CATALOG_DIR.glob("*.json")))
                   if c.get("enabled")]
    return _LOADED


def _price_unit(cat: dict) -> dict:
    """単価の表示の単位（BACKLOG 0i）。カタログの price_unit（例 "100mL"）と price_per（その単位が unit の何個分か。例 0.1）で、
    「1Lあたり」を「100mLあたり」のように中身より小さい単位で見せる。量（〇L分）・範囲の判定・並び順は unit のまま。
    無いときは unit のまま（price_unit=unit, price_per=1）。per_label は「〇〇あたり」の〇〇（"1L" や "100mL"）"""
    cat.setdefault("price_unit", cat.get("unit", ""))
    cat.setdefault("price_per", 1)
    pu = cat["price_unit"]
    cat["per_label"] = pu if pu[:1].isdigit() else f"1{pu}"
    return cat


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    return re.sub(r"\s+", "", s).upper()


# 配送方法の注記（「【追跡可能メール便2個まで】」「【メール便対応1個】」など）。「N個まで」を N 個セットと読まないよう、
# 全カタログで判定の前に取り除く。セット・入数・×・ケース・箱を含む注記（「(送料無料・まとめ買い×6個セット)」など）は残す
SHIP_NOTE_RE = re.compile(r"【(?=[^】]*(?:メール便|ネコポス|ゆうパケット|クリックポスト|宅急便コンパクト|コンパクト))"
                          r"(?![^】]*(?:セット|×|X|\*|入|ケース|箱|パック|本))[^】]*】")
# セールの名前。「ブラックフライデー」の「ブラック」などを、色・味の語（must・not・exclude）と取り違えないよう、判定の前に取り除く
SALE_RE = re.compile(r"ブラックフライデー|ホワイトデー")


# 「(1ケース販売)「商品名」24個の詰合せ」：同じ商品だけのケースなのに「詰合せ」の除外語で外れるので、「商品名×24個セット」と読む。
# 「」が 1 つだけで、商品名全体がこの形のときだけ（違う商品の詰め合わせは今までどおり外す）
SAME_CASE_RE = re.compile(r"^\((?:\d{0,2}ケース|まとめ)販売\)「([^「」]+)」(\d{1,3})個の詰め?合わ?せ$")


# 購入数の制限の表記（「お1人様2箱限り」「お一人様3個まで」「1注文につき2ケースまで」など）と、送り方の注記（「3ケースまで1口で発送可」「2ケースまで同梱可」）
LIMIT_RE = re.compile(r"(?:お?[1一]人様?|おひとり様|1注文(?:につき)?|1回(?:の注文)?(?:につき)?)(?:につき)?\d{1,2}"
                      r"(?:箱|個|点|セット|ケース|パック|CS)?(?:限り|まで|限定)"
                      r"|(?<!\d)\d{1,2}ケース(?:まで|迄)(?:1個?口|同梱)")


# 「【法人限定】」「法人(会社・企業)様限定」「法人・企業様限定販売」など、個人が買えない出品。全カタログで外す（BACKLOG 7ak）。
# 「法人様向け」「法人宛のみ送料無料」「法人限定送料無料」は個人も買えるので残す
CORP_ONLY_RE = re.compile(r"法人(?:(?!のみ|向け|歓迎|宛)[^\]】|]){0,14}?(?:限定|専用)(?!で?送料)")
# 「★長崎県内発送限定/店頭受取★」「【神奈川県内配送限定】」など、1 つの都道府県の中だけに届く出品。全カタログで外す
AREA_ONLY_RE = re.compile(r"[都道府県]内(?:への)?(?:発送|配送)限定(?!で?送料)|[都道府県]内限定(?:発送|配送)"
                          r"|(?:店頭|店舗)(?:受取|受け取り|引取|引き取り)(?:のみ|限定|専用)")
# 新品と並べると誤解になる出品（アウトレット・訳あり・中古・展示品・開封品）。カタログの exclude に「中古」「訳あり」は全件あるが、
# 「アウトレット」が無いカタログが 142 件あり、「訳アリ」「わけあり」も多くは無いので、全カタログで外す（_norm 後の大文字で判定）。
# 「【開封】」「(外箱は開封状態でお届け)」は、メール便に入れるため外箱を開けて送る出品（新品の箱入りと条件が違う）
USED_RE = re.compile(r"アウトレット|OUTLET|訳アリ|ワケアリ|ワケあり|わけあり|訳あり|中古|展示品|(?<!未)開封品|(?<!未)開封済"
                     r"|【開封】|外箱は?(?<!未)開封")
# 在庫が無く、すぐには届かない出品。「[予約]」「【予約受付中】」、商品名の頭の「欠品」「【欠品】」、「メーカー欠品中」。全カタログで外す。
# 「(販売終了)」「【売り切れ】」のように括弧で囲んだ販売終了・品切れも外す（ベイシアの「(・販売終了)ポイズ…」。2026-12-22）。
# 「※ご注文時に欠品となる場合がございます」（ふつうは届く）・「[取寄]」「お取り寄せ」（数日で届く）は残す
NO_STOCK_RE = re.compile(r"\[予約\]|【予約[^】]{0,6}】|予約受付中|[【\[]欠品[】\]]|(?:^|[)】\]])欠品|メーカー欠品中"
                         r"|[(【\[]・?(?:販売終了|売り?切れ|品切れ?)[)】\]]")
# 店の最低注文金額を名前に書いた出品（「2980円以上で注文可能」）。その金額より安い出品は単品では買えないので外す（価格がその金額以上なら残す）。
# 「3000円以上で注文可」「3000円以上のご注文で発送」も同じ扱い。「3980円以上で送料無料」「あわせ買い2999円以上で送料お得」のような送料の話は外さない
MIN_ORDER_RE = re.compile(r"(?<!\d)(\d{1,2},?\d{3})円(?:\(税込\))?以上(?:で|の)?(?:ご|お)?(?:注文|購入)"
                          r"(?:可能|可|受付|OK|で(?:発送|出荷)|より(?:発送|出荷)|から(?:発送|出荷))")


def min_order_short(n: str, price: int) -> bool:
    """正規化済みの商品名に最低注文金額が書かれていて、価格がそれより安いか（単品では買えない出品）"""
    m = MIN_ORDER_RE.search(n)
    return bool(m) and price < int(m.group(1).replace(",", ""))


# 数量・パック数の正規表現（qty_regex・pack_regex）の「(\d」の前に付ける「直前が数字でない」条件。
# 商品名は空白を取り除いて読むので、「…244574 1個」（JAN の末尾＋個数）が「…2445741個」になり「41個」と読まれるのを防ぐ。
# qty_rewrite には付けない（「14g×60 14g×60P」→「14G×6014G×60P」のように、正しい表記どうしがつながる例があるため）
_LB_RE = re.compile(r"(?<!\(\?<!\\d\))\(\\d")


@functools.lru_cache(maxsize=None)
def _lb(pat: str) -> str:
    """正規表現の「(\\d」の前に (?<!\\d) を付ける（付いていれば何もしない）"""
    return _LB_RE.sub(r"(?<!\\d)(\\d", pat)


def parse_boxes(n: str, patterns: list[str] | None = None) -> int:
    """正規化済みの商品名から「何箱（何パック）か」を読む（書かれていなければ1）

    patterns（catalogs/<id>.json の pack_regex）を指定すると、上から順に試し、最初に合ったものの
    グループ1を使う。指定がなければ、箱・個・セット・ケース・パックの表記を読む（ドルチェ グスト向け）
    「お1人様2箱限り」「1注文3個まで」のような購入数の制限は、何箱かの表記ではないので先に取り除く
    """
    return _box_match(n, patterns)[0]


def _box_match(n: str, patterns: list[str] | None = None, outer: bool = True) -> tuple[int, str]:
    """parse_boxes の本体。（箱数, 箱数の表記の部分を取り除いた商品名）を返す（表記がなければ (1, 商品名)）。
    outer=False なら、外側のまとめ数を掛けない（「10本入×(2ケース)」の 10）"""
    n = LIMIT_RE.sub(" ", n)

    def hit(m, k: int) -> tuple[int, str]:
        return k * (_outer(n, m.end()) if outer else 1), n[:m.start()] + " " + n[_outer_end(n, m.end()):]

    if patterns:
        for pat in patterns:
            m = re.search(_lb(pat), n)
            if m and int(m.group(1)) > 0:
                return hit(m, int(m.group(1)))
        return 1, n
    m = re.search(r"[×X✕*](\d{1,2})(?:箱|個|セット|ケース|パック)", n)
    if m:
        return hit(m, int(m.group(1)))
    m = re.search(r"(?<!\d)(\d{1,2})箱", n)
    if m and int(m.group(1)) > 0:
        return hit(m, int(m.group(1)))
    m = re.search(r"(?<!\d)(\d{1,2})個セット|(?<!\d)(\d{1,2})セット", n)
    if m:
        return hit(m, int(m.group(1) or m.group(2)))
    m = re.search(r"P(\d{1,2})個", n)
    if m:
        return hit(m, int(m.group(1)))
    return 1, n


# 箱数の表記のすぐ後ろの「×(2ケース)」「入×2セット」（「×3箱入×(2ケース)」＝6箱、「×24個×2セット」＝48個）
OUTER_RE = re.compile(r"(?:入り?)?[×X✕*]\(?([2-9])\)?(?:ケース|セット|CS)")


# 1 個ずつの JAN で、合計の数がはっきり書かれている表記。「1セット(3個)」と「12本入2ケース(24本)」「12本×1ケース 全12本」
SET_OF_RE = re.compile(r"(?<!\d)1セット\((\d{1,3})(?:個|コ|本|袋|パック)(?:入り?)?\)")
CASE_OF_RE = re.compile(r"(?<!\d)(\d{1,3})(?:個|コ|本|袋)(?:入り?)?[×X✕*]?\(?(\d{1,2})(?:ケース|CS)\)?(?:[(,、/]?全?(\d{1,3})(?:個|コ|本|袋))?")
_COUNT_RE = re.compile(r"(?<!\d)(\d{1,3})(?:個|コ|本|袋|パック|P|点|箱|セット|ケース|CS)")


# 1 個の中身（入り数）を書かずに「この JAN の品を N 個」とだけ書く店の決まった形。「単品2個セット …」と、名前の最後の「… × 4点」。
# どちらも N は JAN の品の個数で、中身の数ではない（中身も書いてある出品 3,662 件・283 件で、入り数 × N と全件一致。2026-12-22）
JAN_SET_RE = re.compile(r"(?<!\d)単品(\d{1,2})(?:個|コ)セット|[×X✕*](\d{1,2})点$")
JAN_TAIL_RE = re.compile(r"[×X✕*]\d{1,2}点$")  # 上の後半だけ（qty_rewrite の前に外す）
# 名前の頭の「3個セット」「【6個セット】」も同じ（中身も書いてある採用済みの出品 6,479 件で、1 本ずつ数えるカタログを除いて全件一致。2026-12-23）。
# ただし入り数の違う品番が同じ商品にあるとき（1個入り・2個入りなど）は、どの入り数を N 個かが名前からわからず、
# 1個入りの型番を書いて 2個入りの JAN を付けた出品もあったので、品番が 1 つの商品だけで読む
JAN_SET_HEAD_RE = re.compile(r"^[【\[(]?(\d{1,2})(?:個|コ)セット")


def _jan_set(n: str, boxes: int, flavor: dict | None = None) -> bool:
    """名前に入り数が無くても、JAN の品の入り数 × boxes と読んでよい形か（全カタログ共通）"""
    m = JAN_SET_RE.search(n)
    if m:
        return int(m.group(1) or m.group(2)) == boxes
    m = JAN_SET_HEAD_RE.search(n)
    return bool(m) and flavor is not None and len(flavor["skus"]) == 1 and int(m.group(1)) == boxes


def _set_total(n: str) -> int:
    """1 個ずつの JAN の出品で、書かれている合計の数を読む（読めなければ 0）。ふつうの読み方で数が合わなかったときだけ使う。
    「N本×Mケース」は、合計も書かれていて N×M と合うときだけ（1ケースなら合計が無くてもよい。「2ケース/24本」の 24 が
    1 ケースの本数のこともあるため）。ほかの数（「2個パック」など）が 1 つでも書かれていれば読まない"""
    n = LIMIT_RE.sub(" ", n)
    if m := SET_OF_RE.search(n):
        total = int(m.group(1))
        parts = {1, total}
    elif m := CASE_OF_RE.search(n):
        per, cases = int(m.group(1)), int(m.group(2))
        total = int(m.group(3) or 0) or (per if cases == 1 else 0)
        parts = {1, per, cases, total}
        if per * cases != total:
            return 0
    else:
        return 0
    return total if {int(x) for x in _COUNT_RE.findall(n)} <= parts else 0


def _pack_multiple(n: str, cups: float, qty_re: str, pack_re: list[str] | None) -> int:
    """1個入りの品番（sets_are_packs）で、合計の数量だけを書いた出品のパック数（読めなければ 0）。「72枚入りX20パック」を
    qty_rewrite で「1440枚」にしたものを 20 パックと読む。数量の表記が合計（と 1 パックの数量）だけで、合計が 1 パックの数量の
    2 倍以上の倍数、個数・セットの表記がほかに無いときだけ。1 パックの数量が 1（インク・取替えボトル）の品番では、合計と
    個数の区別がつかない（「4色セット」）ので読まない"""
    if cups < 2 or parse_boxes(n, pack_re) != 1 or re.search(r"\d(?:個|コ|袋|パック|P|点|セット|箱|ケース|組)", n):
        return 0
    big = {float(x) for x in re.findall(qty_re, n)} - {float(cups)}
    if len(big) != 1:
        return 0
    k, rest = divmod(big.pop(), cups)
    return int(k) if not rest and k >= 2 else 0


def _outer(n: str, pos: int) -> int:
    """箱数の表記の直後に外側のまとめ数が続けば、その数（掛け算で読む）。なければ1"""
    m = OUTER_RE.match(n, pos)
    return int(m.group(1)) if m else 1


def _outer_end(n: str, pos: int) -> int:
    """外側のまとめ数の表記があれば、その終わりの位置（なければ pos）"""
    m = OUTER_RE.match(n, pos)
    return m.end() if m else pos


def _rewrite(n: str, rule: list) -> str:
    """qty_rewrite の1件を当てる。3つ目が "mul" なら、置換文字列の {p} を捕まえた数の積にする
    （「4種×10本」→「40本」のように、中身の合計を出すとき）"""
    pat, rep = rule[0], rule[1]
    if len(rule) > 2 and rule[2] == "mul":
        return re.sub(pat, lambda m: rep.replace("{p}", str(math.prod(int(g) for g in m.groups() if g))), n)
    return re.sub(pat, rep, n)


def consistent(n: str, caps: int, cups: int, boxes: int, qty_re: str, inner: int = 1) -> bool:
    """商品名に出てくる個数・杯数が、カタログの値と箱数で説明できるか"""
    allowed = {1, inner, boxes, caps, cups, caps * boxes, round(cups * boxes, 3)}  # 容量は小数のことがある（3.8L×3袋＝11.4L）
    for m in re.finditer(qty_re, n):
        if float(m.group(1)) not in allowed:
            return False
    return True


# 「1本72円（税別）」「1本あたり166円」は単価の説明。「…24本セット」の本数と 2 通りに読まれるので、本数を数える前に取り除く
UNIT_NOTE_RE = re.compile(r"(?<!\d)1(?:本|缶)(?:あたり|当た?り)?約?[\d,]+円")
# 缶のお酒の「350ml×2ケース」。350・500ml 缶は 1 ケース 24 本なので（ケース数と本数の両方が書いてある出品で、
# case_only を付けたカタログの全件が一致。2026-12-22）、本数がどこにも無くケース数だけのときに読む
CASE_ONLY_RE = re.compile(r"(?:350|500)(?:ML)?(?:缶)?[×X✕*]?([1-9])ケース(?!\d|まで|以上|限り)")


# 1本ごとの JAN で、本数を「入数:24」と書く表記。1 本の品の入り数なので、そのまま本数と読む（loose の品だけ）
LOOSE_COUNT_RE = re.compile(r"(?<!\d)入数[:：](\d{1,3})(?![\d本個缶])")
# 「200ml×12」「1L x 6」（空白は取り除いて読む）：容量のすぐ後ろの、単位の無い「×N」も本数（loose の品だけ）。
# 後ろにさらに「×」が続くもの（「350ml×6×4」）は、どれが本数か決まらないので読まない
VOL_TIMES_RE = re.compile(r"(?<=\d)(ML|L)[×X✕*](\d{1,2})(?![\d.×X✕*]|ML|L|G|本|個|缶|入|P|袋|パック|セット|ケ|CS|箱|ロ)")
# 「3個パック×10(30本入り)」：パックの本数 × パック数と、括弧の合計が合うときだけ、合計の本数と読む（loose の品だけ）
PACK_TOTAL_RE = re.compile(r"(?<!\d)(\d{1,2})(?:個|本)(?:パック|P)[×X✕*](\d{1,2})\((\d{1,3})本入?り?\)")
# 「500ml×6本【4個セット】」「200ml×24本×2個セット」：容量 × 1パックの本数のすぐ後ろのセット数は、本数 × セット数と読む
# （loose の品だけ。名前に出てくる個数がこの 2 つと積だけのとき。「350ml×6×4」のように単位の無い × の続きは読まない）
VOL_SET_RE = re.compile(r"(?<=\d)(?:ML|L)[×X✕*](\d{1,2})(?:本|缶)(?:[×X✕*]|【)([2-9])個セット")


def _case_only(n: str, per: int) -> int:
    """本数の表記が無い「Nケース」を N × per 本と読む（読めなければ 0）。ほかの個数の表記が 1 つでもあれば読まない"""
    ms = {m.group(1) for m in CASE_ONLY_RE.finditer(n)}
    all_cases = set(re.findall(r"(?<!\d)(\d{1,2})(?:ケース|CS|箱)", n))
    if len(ms) != 1 or all_cases != ms or re.search(r"\d(?:本|缶(?!\d?ケース)|個|入|袋|パック|P(?!%)|セット)", n):
        return 0
    return int(ms.pop()) * per


def _case_total(n: str, sku: dict, cat: dict) -> int:
    """「【ケース販売】…25m×72ロール」：パック数を書かず、合計の数だけを書いた出品のパック数（読めなければ 0）。
    合計が 1 通りだけで入り数の倍数、1 個の長さの表記（25m）が品番と同じときだけ。
    「8ロール入 1セット(16ロール入り)」も、括弧の合計 ÷ 入り数と読む（数の表記が入り数と合計だけ、ほかの個数の表記が
    「1セット」のほかに無く、長さの表記があれば品番と同じときだけ）"""
    total = {int(x) for x in re.findall(_lb(cat["qty_regex"]), n)}
    size = {float(x) for x in re.findall(r"(?<![\d.])(\d{2,3}(?:\.\d)?)M(?!M|L)", n)}
    m = re.search(r"(?<!\d)1セット\((\d{1,3})", n)
    if m and re.match(_lb(cat["qty_regex"]), n[m.start(1):]):
        boxes, rest = divmod(int(m.group(1)), sku["count"])
        others = {int(x) for x in re.findall(r"(?<!\d)(\d{1,3})(?:個|コ|袋|パック|PK|P|点|セット|箱|ケース|束)", n)}
        if not rest and boxes > 1 and total <= {sku["count"], int(m.group(1))} and others <= {1} \
                and size <= {sku["units"] / sku["count"]}:
            return boxes
    if "ケース" not in n or len(total) != 1:
        return 0
    boxes, rest = divmod(total.pop(), sku["count"])
    size = {float(x) for x in re.findall(r"(?<![\d.])(\d{2,3}(?:\.\d)?)M(?!M|L)", n)}
    return boxes if not rest and boxes > 1 and size == {sku["units"] / sku["count"]} else 0


# 1本ごとの JAN で、本数・ケース・セットの表記がどこにも無い出品（「お～いお茶 緑茶 600ml」「有機豆乳 無調整 1L」）を 1 本売りと読む
# （カタログの loose_single があるときだけ）。「1本」「×1本」「単品」「バラ1本」は書いてあってよい。ケース売りを 1 本と読み違えても
# 単価が実際より高く出るだけで、最安を安く見せる誤りにはならない（さらに unit_price_range で 4 倍以上の値段の出品は外れる）
LOOSE_ONE_RE = re.compile(r"[×X✕*]?(?<!\d)1(?:本|缶|個)(?:入り?)?(?![個本缶])")
LOOSE_MANY_RE = re.compile(r"\d(?:本|缶|個|入|袋|パック|P(?!%)|セット|ケース|CS|箱|ダース|コ|ロ|点|ホン)|[×X✕*]\d|ケース|まとめ|セット|箱|ダンボール|段ボール|業務用")


def _loose_single(n: str) -> bool:
    """本数の表記が無い（または「1本」だけの）出品か"""
    return not LOOSE_MANY_RE.search(LOOSE_ONE_RE.sub(" ", UNIT_NOTE_RE.sub(" ", n)))


# 「24本×10(240本)」：1ケースの本数 × ケース数（単位なし）のすぐ後ろの括弧に、その積の合計が書かれている表記（loose の品だけ）
TIMES_TOTAL_RE = re.compile(r"(?<!\d)(\d{1,2})本(?:入り?)?[×X✕*](\d{1,2})\((\d{1,3})本(?:入り?)?\)")


def loose_count(n: str, cases: int, case_sizes: list[int], units: list[str] | None = None, cap_base: int = 150) -> int:
    """1本ごとの JAN の出品で、合計の本数を商品名から読む（読めなければ 0）

    「6本×2ケース(12本)」「24本×2箱」「2ケース(12本)」「1セット(48本)」「2L×6個」「185G×30缶」など。
    出てくる本数が「1ケースの本数」と「その×ケース数」で説明できるものだけ使う。
    数える単位は 本・個・缶 と、units（カタログの loose_units。例 ["袋", "パック"]）
    cap_base は合計の上限（カタログの loose_max。無ければ 150 本）
    """
    # 合計の上限は cap_base（ふつう 150 本）。ケース数を読めたときは「1ケースの本数×ケース数」まで（「350ml×12ケース/288本」の 288 本を読む）。
    # 1 本あたりの値段は、このあと unit_price_range で確かめる
    cap = max(cap_base, max(case_sizes, default=0) * cases)
    # 「(24本入×2セット(1本525ML))」「1缶185G」の「1本525ML」は1本の容量の説明なので、本数として数えない
    # （「×12本1000ML」の 12 は本数なので、外すのは「1本」のときだけ）
    # 「200ml×2ケース/24本」「×2ケース/48本」の「Nケース/M本」は、M を合計の本数として読む（BACKLOG 7z。
    # 店『ITO』の「2ケース/24本」は合計24本で、24×2＝48本ではない）。ケース数が箱数の読み取りと合うときだけ
    m = re.search(r"(?<!\d)(\d{1,2})(?:ケース|CS)[/／](\d{1,3})本", n)
    if m and int(m.group(1)) == max(cases, 1) and int(m.group(2)) % int(m.group(1)) == 0:
        total = int(m.group(2))
        return total if 2 <= total <= cap else 0
    n = UNIT_NOTE_RE.sub(" ", n)
    # 「24本×10(240本)」は、1ケースの本数がこの品のケースの本数で、積が括弧の合計と合い、ほかの個数の表記が無いときだけ
    if (m := TIMES_TOTAL_RE.search(n)) and cases <= 1:
        per, sets, total = (int(x) for x in m.groups())
        others = {int(x) for x in re.findall(r"(?<!\d)(\d{1,3})(?:本|個|缶|入|袋|パック|P(?!%)|セット|ケース|CS|箱)", n)}
        if per in case_sizes and per * sets == total and others <= {1, per, total}:
            return total if 2 <= total <= cap else 0
    if m := VOL_SET_RE.search(n):
        per, sets = int(m.group(1)), int(m.group(2))
        others = {int(x) for x in re.findall(r"(?<!\d)(\d{1,3})(?:本|個|缶|入|袋|パック|P(?!%)|セット|ケース|CS|箱)", n)}
        return per * sets if others <= {1, per, sets, per * sets} and 2 <= per * sets <= cap else 0
    n = LOOSE_COUNT_RE.sub(r"\1本", n)
    n = VOL_TIMES_RE.sub(r"\1×\2本", n)
    n = PACK_TOTAL_RE.sub(lambda m: f"{m.group(3)}本" if int(m.group(1)) * int(m.group(2)) == int(m.group(3)) else m.group(0), n)
    unit_re = "|".join(["本", "個", "缶", *(re.escape(u) for u in units or [])])
    # 「賞味2027/4/1缶コーヒー」「果実1/2個分」の、日付・分数の「/」の後ろの数は本数と読まない
    nums = {int(m.group(1)) for m in re.finditer(r"(?<!\d)(?<!\d/)(\d{1,3})(?:" + unit_re + ")", n)
            if not (m.group(1) == "1" and re.match(r"\d+(?:\.\d+)?(?:ML|L|G)", n[m.end():]))} - {0}
    if not nums:
        return 0
    per = min(nums)
    if cases <= 1:
        total = per if len(nums) == 1 else 0
    elif len(nums) == 2:
        total = per * cases if per * cases == max(nums) else 0
    elif per in case_sizes:
        total = per * cases
    elif per % cases == 0 and per // cases in case_sizes:
        total = per  # 「48本(2ケース)」は合計
    else:
        total = 0
    return total if 2 <= total <= cap else 0


def expiry_ok(n: str, min_days: int, today: str) -> bool:
    """商品名の「賞味期限 2028年2月」「期限2027.8以降」「賞味期限:3ヵ月以上」などが、今日から min_days 日以上先か

    期限の表記が無ければ True。期限の言葉があって日付が読めないもの・近いもの（見切り販売など）は False
    """
    i = n.find("期限")
    if i < 0:
        return True
    t = n[i + 2:i + 24]
    limit = datetime.strptime(today, "%Y-%m-%d") + timedelta(days=min_days)
    m = re.match(r"[:：]?(?:は|が)?(20\d\d)[年./\-](\d{1,2})", t)
    if m and 1 <= int(m.group(2)) <= 12:
        y, mo = int(m.group(1)), int(m.group(2))
        end = datetime(y + mo // 12, mo % 12 + 1, 1) - timedelta(days=1)  # その月の末日まで有効とみなす
        return end >= limit
    m = re.match(r"[:：]?(?:残り)?(\d{1,2})[ヵヶカケか箇]?月以上", t)
    if m:
        return int(m.group(1)) * 30 >= min_days
    return False


EXPIRY_SOON_DAYS = 30  # 期限の日付がこの日数より近い（または過ぎた）出品は、どのカタログでも外す（BACKLOG 7ah）
_EXPIRY_AFTER = re.compile(r"期限[^\d]{0,4}(20\d\d|[2-3]\d(?=[./]\d{1,2}[./]\d))[年./\-](1[0-2]|0?[1-9])(?!\d)(?:[月./\-](3[01]|[12]\d|0?[1-9])(?![\d年月]))?")
_EXPIRY_BEFORE = re.compile(r"(?<!\d)(20\d\d|[2-3]\d)[年./](1[0-2]|0?[1-9])月(?:(3[01]|[12]\d|0?[1-9])日)?(?:賞味|消費|使用)?期限")


def expiry_soon(n: str, today: str, days: int = EXPIRY_SOON_DAYS) -> bool:
    """商品名に書かれた期限の日付が、今日から days 日以内か過去なら True（見切り販売の値段を最安に出さないため）。
    日付がはっきり読めるものだけを見る。「賞味期限：4ヶ月以上」「使用推奨期限10年」などは False。
    日が無ければその月の末日までとみなし、日付が 2 つ以上あれば、いちばん先のもので判断する"""
    ends = []
    for m in [*_EXPIRY_AFTER.finditer(n), *_EXPIRY_BEFORE.finditer(n)]:
        y, mo = int(m.group(1)), int(m.group(2))
        y += 2000 if y < 100 else 0
        last = datetime(y + mo // 12, mo % 12 + 1, 1) - timedelta(days=1)
        ends.append(last.replace(day=min(int(m.group(3)), last.day)) if m.group(3) else last)
    return bool(ends) and max(ends) < datetime.strptime(today, "%Y-%m-%d") + timedelta(days=days)


def _mlabel(fl: dict) -> str:
    """交換目安の表示（months_text があればそれ。例：「4週間」。無ければ「N か月」）"""
    return fl.get("months_text") or f"{fl['months']}か月"


def _search_tail_cut(n: str, cat: dict, group: dict, flavor: dict) -> str:
    """除外語の判定だけに使う商品名。「商品名 | 米びつ 防虫 共働き家庭 新生活」のように、店が「|」の後ろに並べる検索用の語を
    取り除く（BACKLOG 7m）。後ろを切るだけなので、除外語に当たる出品が増えることはない。「|」の前に必須語（require_all・
    見出しの require_any・商品の must）がそろっていないとき（「|」の後ろに商品名がある並び）は切らない"""
    i = n.rfind("|")
    if i <= 0:
        return n
    head = n[:i]
    if not all(_norm(k) in head for k in cat.get("require_all", []) + flavor["must"]):
        return n
    if group.get("require_any") and not any(_norm(k) in head for k in group["require_any"]):
        return n
    return head


def _jan_packs(n: str, cat: dict, flavor: dict, boxes: int) -> bool:
    """入り数の表記が無いまとめ売りを、JAN の品番の入り数 × boxes と読んでよいか（商品に jan_packs があるときだけ）。
    入り数の品だとわかる語（「徳用」「20組」など）があり、入り数らしい表記（「20枚」）がどこにも無く、
    個数の表記が boxes の 1 通りだけのとき。「1個…3個」「3個×2セット」のように数が 2 通り以上あるものは読まない（単価が安く出る誤りを防ぐ）"""
    if not any(_norm(w) in n for w in flavor.get("jan_packs", [])):
        return False
    n = LIMIT_RE.sub(" ", n)
    # 「3個セット」「2個パック」の「個」は JAN の品の個数で、入り数ではない（count_word が「個」のカタログ）
    if re.search(r"\d\s*" + re.escape(cat["count_word"]) + r"(?!セット|パック|まとめ)", n):
        return False
    return {int(x) for x in re.findall(r"(\d+)(?:入り?)?(?:個|コ|箱|袋|パック|点|セット|ケース)", n)} == {boxes}


def match_offer(cat: dict, flavor: dict, sku: dict, raw: dict, today: str | None = None,
                why: list | None = None) -> dict | None:
    """出品1件をカタログの品番に当てる。合わなければ None。why（リスト）を渡すと、除外の理由を1つ追加する
    （scripts/catalog_tool.py の目視確認用。結果は変わらない）"""
    def no(reason: str):
        if why is not None:
            why.append(reason)
        return None

    jan, caps, cups = sku["jan"], sku["count"], sku["units"]
    qty_re = _lb(cat["qty_regex"])
    name = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(raw.get("name", "")))).strip()
    n = SAME_CASE_RE.sub(r"\1×\2個セット", SALE_RE.sub("", SHIP_NOTE_RE.sub("", _norm(name))))
    for pat in cat.get("name_strip", []):  # 店が商品名の後ろに並べる検索用の語（「(アイスコーヒー カプセル DP3 DP2)」など）を、判定の前に取り除く
        n = re.sub(pat, "", n)
    if (raw.get("janCode") or "") != jan or not all(_norm(k) in n for k in cat.get("require_all", [])):
        return no("JAN違い・必須語なし")
    if CORP_ONLY_RE.search(n):
        return no("法人限定")
    if AREA_ONLY_RE.search(n):
        return no("県内だけに届く・店頭受取のみの出品")
    if USED_RE.search(n):
        return no("アウトレット・訳あり・中古")
    if NO_STOCK_RE.search(n):
        return no("予約・欠品")
    if min_order_short(n, int(raw.get("price") or 0)):
        return no("最低注文金額に届かない")
    group = next(g for g in cat["groups"] if g["id"] == flavor["group"])
    if group.get("require_any") and not any(_norm(k) in n for k in group["require_any"]):
        return no("見出しの必須語なし")
    if any(_norm(k) in n for k in group.get("forbid", [])):
        return no("見出しの禁止語")
    if not all(_norm(k) in n for k in flavor["must"]) or any(_norm(k) in n for k in flavor["not"]):
        return no("商品の必須語なし・禁止語")
    skip = set(group.get("exclude_skip", []))  # 見出しごとに外す除外語（ポット型浄水器のカートリッジの「ポット型」など）
    if any(_norm(k) in _search_tail_cut(n, cat, group, flavor) for k in cat.get("exclude", []) if k not in skip):
        return no("除外語")
    if "expiry_min_days" in cat and not expiry_ok(n, cat["expiry_min_days"], today or datetime.now().strftime("%Y-%m-%d")):
        return no("賞味期限の表記")
    if expiry_soon(n, today or datetime.now().strftime("%Y-%m-%d")):
        return no("期限が近い・過ぎている")
    own = _norm(flavor["name"]) + "|" + "|".join(_norm(k) for k in flavor["must"])
    if any(_norm(w) in n and _norm(w) not in own for w in cat.get("flavor_words", [])):
        return no("ほかの味の名前")
    # 名前の最後の「… × 20点」（JAN_SET_RE。JAN の品の個数）は、書き換えの前に外して後で戻す。「72枚入×20点」の「72枚入×20」が
    # 書き換えで「1440枚」（中身の掛け算）になり、20 点のまとめ売りと読めなくなるのを防ぐ
    tail = m.group(0) if (m := JAN_TAIL_RE.search(n)) and cat.get("qty_rewrite") else ""
    n = n[:len(n) - len(tail)]
    for rule in cat.get("qty_rewrite", []):  # 「14G×20P」→「14G20本」など、1袋の中身の表記を数量表記にそろえる
        n = _rewrite(n, rule)
    n += tail
    if sku.get("loose"):
        bottles = loose_count(n, parse_boxes(n, cat.get("pack_regex")), sku.get("case_sizes", []), cat.get("loose_units"),
                             cat.get("loose_max", 150))
        if not bottles and cat.get("case_only"):
            bottles = _case_only(n, cat["case_only"])
        if not bottles and cat.get("loose_single") and _loose_single(n):
            bottles = 1
        if not bottles:
            return no("本数を読めない")
        boxes, cups = 1, cups * bottles  # 出品1件＝1セット（本数は出品ごと）
    else:
        boxes = parse_boxes(n, cat.get("pack_regex"))
        # 1 個ずつの JAN の「10本入×(2ケース)」：20 本と読んだとき、1 ケースの本数（10）が書いてあってもよい
        inner = _box_match(n, cat.get("pack_regex"), outer=False)[0] if caps == 1 else boxes
        ok = 1 <= boxes <= cat.get("max_packs", 24) and consistent(n, caps, cups, boxes, qty_re, inner)
        if not ok and caps == 1 and flavor.get("sets_are_packs"):
            boxes = _set_total(n) or _pack_multiple(n, cups, qty_re, cat.get("pack_regex"))
            ok = 1 <= boxes <= cat.get("max_packs", 24)
        # 入り数＝数量の品番（ナプキン 26枚）でも、「26枚×2」を qty_rewrite で「52枚」にした出品を 2 パックと読む
        if not ok and caps == cups and flavor.get("sets_are_packs") and (k := _pack_multiple(n, cups, qty_re, cat.get("pack_regex"))):
            boxes, ok = k, k <= cat.get("max_packs", 24)
        if not ok and boxes == 1 and cat.get("case_total"):
            boxes = _case_total(n, sku, cat)
            ok = 1 < boxes <= cat.get("max_packs", 24)
        if not ok:
            return no("セット数が範囲外・数量の表記が合わない")
    # 1個入りしかない品番では「N個セット」を N 箱と読む。one_size のカタログ（全品が同じ入り数）では「N箱」だけでも N 箱と読む
    single = (flavor.get("sets_are_packs") and caps == 1) or cat.get("one_size")
    if boxes > 1 and not single:  # まとめ売りは、1箱の個数か杯数（または合計）が商品名に書かれているものだけ使う
        stated = {float(m.group(1)) for m in re.finditer(qty_re, n)}
        if not stated & {caps, cups, caps * boxes, round(cups * boxes, 3)} - {1, boxes}:
            # 入り数＝箱数（「6本入×6個」）のときは、箱数の表記の部分を取り除いた商品名に入り数が書かれていればよい
            rest = {float(m.group(1)) for m in re.finditer(qty_re, _box_match(n, cat.get("pack_regex"))[1])}
            if (boxes not in {caps, cups} or not rest & {caps, cups} - {1}) \
                    and not _jan_packs(n, cat, flavor, boxes) and not _jan_set(n, boxes, flavor):
                return no("まとめ売りで1パックの数量の表記なし")
    price = int(raw.get("price") or 0)
    if price <= 0:
        return no("価格なし")
    total = round(cups * boxes, 3)  # 単位が L のとき（550ml×24本＝13.2L など）は小数になる
    lo, hi = flavor.get("unit_price_range") or cat["unit_price_range"]  # 単1形など、1単位の値段が大きく違う商品は品番ごとに上書きできる
    if not lo <= price / total <= hi:  # 1杯あたりがあり得ない価格の出品は除外
        return no("単位あたりの価格が範囲外")
    seller = raw.get("seller") or {}
    return {
        "offer_code": f"yahoo:{seller.get('sellerId', '')}:{raw.get('code', '')}",
        "catalog": cat["id"], "flavor": flavor["id"], "jan": jan, "name": name[:200], "url": raw.get("url", ""),
        "image_url": (raw.get("image") or {}).get("medium", ""), "shop": seller.get("name", ""),
        "price": price, "boxes": boxes, "cups": total,
        "shipping": int((raw.get("shipping") or {}).get("code") or 1),
        "review_count": int((raw.get("review") or {}).get("count") or 0),
    }


LOW_SHOPS = 3  # 中央値よりずっと安い出品を残すのに要る、同じくらいの値段（±10%）の店の数


def _sane(offers: list[dict], per_box_cups: int) -> list[dict]:
    """1箱あたりの価格が、同じ商品の中央値から大きく外れる出品を除く（箱数の読み違い対策）。
    ただし高い店が多い商品では本物の最安も中央値の 0.55 倍を下回る（2L の水 6 本など）ので、0.4 倍までは、
    箱数の読み違いが起きない 1 箱の出品で、同じくらいの値段の店が LOW_SHOPS 以上あれば残す"""
    if len(offers) < 3:
        return offers

    def per(o):
        return o["price"] * per_box_cups / o["cups"]
    med = statistics.median(per(o) for o in offers)

    def ok(o):
        p = per(o)
        if 0.55 * med <= p <= 1.8 * med:
            return True
        if o["boxes"] != 1 or not 0.4 * med <= p < 0.55 * med:
            return False
        return len({x["shop"] for x in offers if x["boxes"] == 1 and 0.9 * p <= per(x) <= 1.1 * p}) >= LOW_SHOPS
    return [o for o in offers if ok(o)]


QUIET_DAYS = 3     # この日数分の記録で最安の単価が同じなら「値動きなし」
URGENT_HOURS = 36  # これより古いものは値動きに関係なく先に取る（_current は 2 日以上前の出品を出さないため）
SLOW_INTERVAL = 4.5  # カタログの取得中に 429 が出たあとの問い合わせの間隔（秒）
# 429 のあと、続けて SLOW_RECOVER 回 429 が出なければ元の間隔に戻す。戻したあとにまた 429 が出たら、戻すまでの回数を倍にする（続けて出る回は広げたまま）。
# 以前はその回の残りをずっと 4.5 秒にしていて、429 が 1 回だけの回（2026-12-22 21:05 など）でも、残り 20 分の取得数が半分近くに
# 減っていた（391 回・462 JAN 中 270）。Yahoo の 429 は AppID の合計回数の制限で、手元の作業と重なったときなど、1 回だけで止むことが多い
SLOW_RECOVER = 60
# まとめ売りの 2 回目の問い合わせで、2 回目だけで見つかって判定に通る出品が無かった JAN は、この時間のあいだ 2 回目を省く。
# 省いても採用の結果（_sane に渡す出品）は 1 回目だけのときと同じ。時間が過ぎたら、新しいまとめ売りが出ていないかを確かめ直す
SETS_RECHECK_HOURS = 24
# この実行での取得の集計（Actions のログで効果を見る。run.py が出す）
FETCH_STATS = {"sets": 0, "sets_skipped": 0, "limited_jans": [], "slow_off": 0}
_PACE: dict = {"limited": None, "slow": False, "streak": 0, "need": SLOW_RECOVER, "slows": 0}


def pace_reset() -> None:
    """取得の集計と、429 のあとの間隔の状態を初めに戻す（run.py が、カタログの取得の前に呼ぶ）"""
    from . import yahoo
    FETCH_STATS.update(sets=0, sets_skipped=0, limited_jans=[], slow_off=0)
    _PACE.update(limited=yahoo.STATS["before_catalogs"], slow=False, streak=0, need=SLOW_RECOVER, slows=0)


def _gap(interval: float) -> float:
    """次の問い合わせまでの間隔。カタログの取得中に 429 が出たら SLOW_INTERVAL にし、続けて need 回出なければ戻す"""
    from . import yahoo
    lim = yahoo.STATS["limited"]
    if _PACE["limited"] is None:
        _PACE["limited"] = yahoo.STATS["before_catalogs"]
    if lim > _PACE["limited"]:
        if _PACE["slow"]:  # 広げている間の 429（やり直しの 429 も）は、数え直すだけ
            _PACE.update(limited=lim, streak=0)
        else:  # 元の間隔に戻したあとにまた出たら、戻すまでの回数を倍に
            _PACE.update(limited=lim, slow=True, streak=0, slows=_PACE["slows"] + 1,
                         need=SLOW_RECOVER * 2 ** min(_PACE["slows"], 4))
    elif _PACE["slow"]:
        _PACE["streak"] += 1
        if _PACE["streak"] >= _PACE["need"]:
            _PACE["slow"] = False
            FETCH_STATS["slow_off"] += 1
    return max(interval, SLOW_INTERVAL) if _PACE["slow"] else interval


def _skip_sets(r, ts: str) -> bool:
    """前回のまとめ売りの 2 回目で、2 回目だけの出品が判定に 1 件も通らず、それから SETS_RECHECK_HOURS 経っていないか"""
    if r is None or r["sets_new"] != 0 or not r["sets_at"]:
        return False
    return datetime.fromisoformat(ts) - datetime.fromisoformat(r["sets_at"]) < timedelta(hours=SETS_RECHECK_HOURS)


def _quiet(con, today: str) -> set:
    """直近 QUIET_DAYS 日分の記録で、1日の最安の単価が変わっていない (カタログID, JAN)。
    記録が足りないものは入れない"""
    since = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=QUIET_DAYS + 3)).strftime("%Y-%m-%d")
    days: dict = {}
    for r in con.execute("SELECT o.catalog AS c, o.jan AS j, d.date AS dt, MIN(1.0 * d.min_price / d.cups) AS v "
                         "FROM cap_daily d JOIN cap_offers o ON o.id = d.offer "
                         "WHERE d.date >= ? GROUP BY o.catalog, o.jan, d.date ORDER BY d.date", (since,)):
        days.setdefault((r["c"], r["j"]), []).append(round(r["v"], 4))
    return {k for k, v in days.items() if len(v) >= QUIET_DAYS and len(set(v[-QUIET_DAYS:])) == 1}


SETS_AHEAD_HOURS = 6  # sets_query を入れた直後の JAN を、何時間ぶん古いものとして扱うか（BACKLOG 7af）


def plan(con, catalogs: list[dict], ts: str, max_per_run: int = 200, min_interval_hours: float = 0) -> set:
    """今回取得する (カタログID, JAN) を選ぶ（BACKLOG S2：取得の分担）。
    一度も取れていないもの → URGENT_HOURS より古いもの → 残りを古い順、で max_per_run 件。
    1 日で回り切れていないとき（24 時間より古いものがあるとき）だけ、値動きの無いもの（_quiet）の経過時間を
    半分に数えて後に回す（BACKLOG 7ac）。
    min_interval_hours 以内に取得できたものは今回は取らない。JAN が増えても1回の取得時間が伸びず、
    3時間ごとの実行で順番に回る（1日8回 × max_per_run ≥ JAN 数なら、全 JAN が24時間以内に1回は取れる）"""
    _schema(con)
    rec = {(r["catalog"], r["jan"]): r for r in con.execute("SELECT * FROM cap_fetch")}
    now = datetime.fromisoformat(ts)
    tight = any(r["last_ok"] and now - datetime.fromisoformat(r["last_ok"]) > timedelta(hours=24)
                for cat in catalogs for fl in cat["items"] for sku in fl["skus"] if (r := rec.get((cat["id"], sku["jan"]))))
    quiet = _quiet(con, ts[:10]) if tight else set()
    cand = []
    for cat in catalogs:
        for fl in cat["items"]:
            for sku in fl["skus"]:
                key = (cat["id"], sku["jan"])
                r = rec.get(key)
                ok = r["last_ok"] if r and r["last_ok"] else ""
                if ok and min_interval_hours and now - datetime.fromisoformat(ok) < timedelta(hours=min_interval_hours):
                    continue
                age = (now - datetime.fromisoformat(ok)).total_seconds() / 3600 if ok else None
                if age is None:
                    rank = (0, 0.0)
                elif age >= URGENT_HOURS:
                    rank = (1, -age)
                else:
                    # まとめ売りの探し直し（sets_query）を入れたばかりで、まだ探し直していないものは少し先に取る
                    ahead = SETS_AHEAD_HOURS if cat.get("sets_query") and not r["sets"] else 0
                    rank = (2, -(age / 2 if key in quiet else age) - ahead)
                cand.append((rank, (r["last_try"] or "") if r else "", key))
    cand.sort(key=lambda c: (c[0], c[1]))
    # max_per_run は問い合わせの回数の上限。まとめ売りを探し直すカタログ（sets_query）は 1 JAN で 2 回と数える。
    # ただし前回の結果が 50 件に届かなかった JAN と、2 回目を省く JAN（_skip_sets）は、探し直しが起きない（fetch を参照）ので 1 回
    cost = {cat["id"]: 2 if cat.get("sets_query") else 1 for cat in catalogs}
    out, used = set(), 0
    for _, _, key in cand:
        r = rec.get(key)
        hits = r["hits"] if r else None
        used += 1 if (hits is not None and hits < 50) or _skip_sets(r, ts) else cost[key[0]]
        if used > max_per_run:
            break
        out.add(key)
    return out


def freshness(con, catalogs: list[dict], ts: str) -> str:
    """取得の遅れの集計（1行。Actions のログで、1 日で回り切っているかを見る）"""
    _schema(con)
    now = datetime.fromisoformat(ts)
    rec = {(r["catalog"], r["jan"]): r["last_ok"] for r in con.execute("SELECT * FROM cap_fetch")}
    keys = {(cat["id"], sku["jan"]) for cat in catalogs for fl in cat["items"] for sku in fl["skus"]}
    ages = [(now - datetime.fromisoformat(rec[k])).total_seconds() / 3600 for k in keys if rec.get(k)]
    quiet = _quiet(con, ts[:10]) & keys  # plan() で後に回しているので、24 時間超のうち何件かを分けて出す
    late = sum(1 for k in quiet if rec.get(k) and now - datetime.fromisoformat(rec[k]) > timedelta(hours=24))
    return (f"未取得 {len(keys) - len(ages)}・24時間超 {sum(a > 24 for a in ages)}（うち値動きなし {late}）・48時間超 {sum(a > 48 for a in ages)}・"
            f"最も古い {max(ages, default=0):.1f} 時間・値動きなし {len(quiet)}（全 {len(keys)}）")


def order(con, catalogs: list[dict], only: set | None) -> list[dict]:
    """取得するカタログの順番。今回の対象（only）のうち、最後に取得できた時刻が一番古い JAN を持つカタログから
    （一度も取れていない JAN＝新しく足したカタログが先頭）。締め切りで打ち切られても、新しいカタログが
    後回しにならないようにする。同じなら元の順（config の並び）のまま"""
    _schema(con)
    ok = {(r["catalog"], r["jan"]): r["last_ok"] or "" for r in con.execute("SELECT * FROM cap_fetch")}

    def key(cat):
        ks = [ok.get((cat["id"], sku["jan"]), "") for fl in cat["items"] for sku in fl["skus"]
              if only is None or (cat["id"], sku["jan"]) in only]
        return (0, min(ks)) if ks else (1, "")
    return sorted(catalogs, key=key)


def from_sets(i: int, offer: dict) -> bool:
    """まとめ売りの探し直し（i 番目＝50 件目以降）で来た、高い 1 箱売りか。使わない
    （混ぜると中央値が上がり、1 箱の本当の最安が _sane で消えることがあるため。ハイター特大で実際にあった）"""
    return i >= 50 and offer["boxes"] == 1


SETS_FROM = 1.7  # まとめ売りを探す問い合わせの下限（1 箱の最安の何倍から）。2 箱セットの値引きを見込んで 2 より小さくする


def _sets_from(cat: dict, fl: dict, sku: dict, hits: list[dict], today: str) -> int:
    """まとめ売りだけを探し直すときの値段の下限（円）。1 回目の結果に採用できるまとめ売りが 2 種類（2個・3個など）以上あれば 0（探し直さない）。
    1 種類だけなら探し直す（デオシート プレミアム 54枚は、2 袋だけが見つかって 1 袋あたりがいちばん安い 6 袋のケースを逃していた）"""
    offers = [o for o in (match_offer(cat, fl, sku, h, today) for h in hits) if o]
    if not offers or len({o["boxes"] for o in _sane(offers, sku["units"]) if o["boxes"] > 1}) > 1:
        return 0
    return int(min(o["price"] for o in offers) * SETS_FROM)


def misses(checked: list[tuple[dict, str]]) -> dict:
    """外れた出品 [(生の結果, 理由)] を cap_miss の1行分に数える。名前は、まとめ売り（pack）を先に、安い順（取得の順）で残す"""
    out = {"pack": 0, "qty": 0, "loose": 0, "excluded": 0, "other": 0}
    names, seen = [], set()
    for raw, reason in checked:
        code = ((raw.get("seller") or {}).get("sellerId", ""), raw.get("code", ""))
        if code in seen:  # まとめ売りの探し直しで、同じ出品が 2 回来ることがある
            continue
        seen.add(code)
        kind = MISS_WHY.get(reason) or ("excluded" if reason == "除外語" else "other")
        out[kind] += 1
        if kind in ("excluded", "other"):
            continue
        name = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(raw.get("name") or ""))).strip()[:MISS_NAME_LEN]
        if all(name != x[2] for x in names):
            names.append([kind, int(raw.get("price") or 0), name])
    names.sort(key=lambda x: x[0] != "pack")
    out["names"] = json.dumps(names[:MISS_NAMES], ensure_ascii=False, separators=(",", ":")) if names else ""
    return out


def _save_misses(con, cid: str, jan: str, ts: str, checked: list, log) -> None:
    """外れた出品の記録。失敗しても、価格の取得は続ける"""
    try:
        con.execute(MISS_SCHEMA)
        con.execute("INSERT OR REPLACE INTO cap_miss (catalog, jan, ts, pack, qty, loose, excluded, other, names) "
                    "VALUES (:catalog, :jan, :ts, :pack, :qty, :loose, :excluded, :other, :names)",
                    {**misses(checked), "catalog": cid, "jan": jan, "ts": ts})
    except Exception as ex:
        log(f"  [{cid}] {jan}: 外れた出品の記録に失敗（取得は続ける） {ex}")


def fetch(con, ts: str, today: str, log=print, catalogs: list[dict] | None = None,
          only: set | None = None, deadline: float | None = None, raw_out: dict | None = None) -> int:
    """only：取得する (カタログID, JAN) の集合（plan() の結果。None なら全部）。
    deadline：time.monotonic() の締め切り。過ぎたら残りは次回（cap_fetch が古い順に拾う）
    raw_out：渡すと、取得した生の結果を raw_out[カタログID][JAN] に入れる（除外した出品の目視用。判定は変わらない）"""
    from . import yahoo
    _schema(con)
    appid = env("YAHOO_CLIENT_ID")
    if not appid:
        log("[catalog] YAHOO_CLIENT_ID が未設定のためスキップ")
        return 0
    total = 0
    interval = float(os.environ.get("PRICELOG_API_INTERVAL", "2.4"))  # 並行作業のときは環境変数で広げる
    for cat in catalogs or []:
        for fl in cat["items"]:
            for sku in fl["skus"]:
                if only is not None and (cat["id"], sku["jan"]) not in only:
                    continue
                if deadline is not None and time.monotonic() > deadline:
                    log(f"  [{cat['id']}] 時間切れのため {sku['jan']} 以降は次回に回す")
                    con.commit()
                    return total
                params = {"appid": appid, "jan_code": sku["jan"], "results": 50, "sort": "+price",
                          "in_stock": "true", "condition": "new", "image_size": 146}
                if env("YAHOO_VC_AFFILIATE_ID"):
                    params["affiliate_type"] = "vc"
                    params["affiliate_id"] = env("YAHOO_VC_AFFILIATE_ID")
                # 安い順に 50 件。カタログに "sets_query": true があり、1 回目が 50 件ちょうどでまとめ売りが 1 種類以下なら、
                # 1 箱の最安の SETS_FROM 倍以上の値段でもう 1 回取る（出品の多い商品は「5本セット」などが先頭の 50 件に入らないため）
                # 前回の 2 回目で、2 回目だけの出品が判定に 1 件も通らなかった JAN は、SETS_RECHECK_HOURS のあいだ 2 回目を省く（_skip_sets）
                hits, sets_done, first_n, sets_ran = None, 1 if cat.get("sets_query") else 0, 0, False
                for query in ("first", "sets"):
                    if query == "sets":
                        low = _sets_from(cat, fl, sku, hits, today)
                        if not low:
                            break
                        if _skip_sets(con.execute("SELECT sets_new, sets_at FROM cap_fetch WHERE catalog=? AND jan=?",
                                                  (cat["id"], sku["jan"])).fetchone(), ts):
                            FETCH_STATS["sets_skipped"] += 1
                            break
                        params = {**params, "price_from": low}
                        first_n = len(hits)
                    part = None
                    started = time.monotonic()
                    try:
                        # 429 のときは _request が 65 秒待って 1 回だけやり直す。ここで重ねて待たない
                        # （1 JAN で最大 195 秒待ち、9 分の持ち時間を使い切っていた。取れなければ次の実行で先に拾う）
                        part = yahoo._request(params).get("hits", [])
                    except yahoo.YahooError as ex:
                        log(f"  [{cat['id']}:{fl['id']}] {sku['jan']}: エラー {ex}")
                        if str(ex).startswith("HTTP 429") and query == "first":  # run.py が、時間が残っていればその回の最後に取り直す
                            FETCH_STATS["limited_jans"].append((cat["id"], sku["jan"]))
                    # 間隔は問い合わせの開始から開始まで（応答待ちの時間を足さない）。応答が遅くても 0.5 秒は空ける
                    # カタログの取得中に 429 が出たら、しばらく間隔を広げる（同じ間隔で続けると 7〜17 商品ごとに 429 が出て、65 秒ずつ待つことになる。_gap）
                    time.sleep(max(_gap(interval) - (time.monotonic() - started), 0.5))
                    if part is not None:
                        hits = (hits or []) + part
                        if query == "sets":
                            sets_ran = True
                            FETCH_STATS["sets"] += 1
                    elif query == "sets":
                        sets_done = 0
                    if hits is None or len(hits) < 50 or not cat.get("sets_query"):
                        break
                con.execute(
                    """INSERT INTO cap_fetch (catalog, jan, last_try, last_ok, hits, sets) VALUES (?, ?, ?, ?, ?, ?)
                       ON CONFLICT(catalog, jan) DO UPDATE SET last_try=excluded.last_try,
                           last_ok=COALESCE(excluded.last_ok, cap_fetch.last_ok), hits=COALESCE(excluded.hits, cap_fetch.hits),
                           sets=CASE WHEN excluded.last_ok IS NULL THEN cap_fetch.sets ELSE excluded.sets END""",
                    (cat["id"], sku["jan"], ts, ts if hits is not None else None, len(hits) if hits is not None else None, sets_done))
                if hits is None:
                    continue
                if raw_out is not None:
                    raw_out.setdefault(cat["id"], {})[sku["jan"]] = hits
                found, missed, first_codes = {}, [], set()
                for i, raw in enumerate(hits):
                    why: list = []
                    o = match_offer(cat, fl, sku, raw, today, why)
                    if not o:
                        missed.append((raw, why[0] if why else ""))
                    if o and from_sets(i, o):
                        continue
                    if o and o["offer_code"] != "yahoo::":
                        found[o["offer_code"]] = o
                        if i < first_n:
                            first_codes.add(o["offer_code"])
                if sets_ran:  # 2 回目だけで見つかって判定に通った出品の数（0 なら、次の SETS_RECHECK_HOURS は 2 回目を省く）
                    con.execute("UPDATE cap_fetch SET sets_at=?, sets_new=? WHERE catalog=? AND jan=?",
                                (ts, len(set(found) - first_codes), cat["id"], sku["jan"]))
                _save_misses(con, cat["id"], sku["jan"], ts, missed, log)
                offers = _sane(list(found.values()), sku["units"])
                for o in offers:
                    con.execute(
                        """INSERT INTO cap_offers (offer_code, catalog, flavor, jan, name, url, image_url, shop, price, boxes,
                               cups, shipping, review_count, first_seen, last_seen, id)
                           VALUES (:offer_code, :catalog, :flavor, :jan, :name, :url, :image_url, :shop, :price, :boxes,
                               :cups, :shipping, :review_count, :ts, :ts, (SELECT COALESCE(MAX(id), 0) + 1 FROM cap_offers))
                           ON CONFLICT(offer_code) DO UPDATE SET catalog=excluded.catalog, flavor=excluded.flavor,
                               jan=excluded.jan, name=excluded.name, url=excluded.url, image_url=excluded.image_url,
                               shop=excluded.shop, price=excluded.price, boxes=excluded.boxes, cups=excluded.cups,
                               shipping=excluded.shipping, review_count=excluded.review_count,
                               last_seen=excluded.last_seen""", {**o, "ts": ts})
                    con.execute(
                        "INSERT OR IGNORE INTO cap_series (catalog, flavor) VALUES (?, ?)", (cat["id"], o["flavor"]))
                    con.execute(
                        """INSERT INTO cap_daily (offer, date, series, cups, min_price)
                           VALUES ((SELECT id FROM cap_offers WHERE offer_code=?), ?,
                               (SELECT id FROM cap_series WHERE catalog=? AND flavor=?), ?, ?)
                           ON CONFLICT(offer, date) DO UPDATE SET min_price=MIN(cap_daily.min_price, excluded.min_price),
                               cups=excluded.cups""",
                        (o["offer_code"], today, cat["id"], o["flavor"], o["cups"], o["price"]))
                log(f"  [{cat['id']}:{fl['id']}] {sku['jan']}（{sku['count']}{cat['count_word']}）: "
                    f"{len(hits)}件中 {len(offers)}件 採用")
                total += len(offers)
    con.commit()
    return total


# ---------------------------------------------------------------- pages
SHIP = {2: ("送料無料", "good"), 3: ("条件付き送料無料", ""), 1: ("送料別", "bad")}


_CURRENT: dict = {}


def _current(con, cid: str, today: str, scale: float = 1) -> dict:
    """商品ごとの現在の出品（各JANの最新取得分のみ。2日以上前のものは使わない）。
    同じカタログで何度も呼ばれる（データの有無・一覧の最安・カタログのページ）ので、表を読んで選んだ結果はカタログごとに
    1 回だけ作って使い回す（DB に書き込みがあれば作り直す）。呼び出し側が書き換えても困らないよう、出品は毎回複製して返す"""
    key = (id(con), con.total_changes, cid, today)
    if key not in _CURRENT:
        _schema(con)
        rows = con.execute("SELECT * FROM cap_offers WHERE catalog=?", (cid,)).fetchall()
        latest = {}
        for r in rows:
            latest[r["jan"]] = max(latest.get(r["jan"], ""), r["last_seen"])
        limit = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=2)).strftime("%Y-%m-%d")
        base: dict = {}
        for r in rows:
            # 法人限定の判定を足す前に記録した出品も、取り直しを待たずに外す
            if r["last_seen"] == latest[r["jan"]] and r["last_seen"][:10] >= limit and not CORP_ONLY_RE.search(_norm(r["name"])) \
                    and not AREA_ONLY_RE.search(_norm(r["name"])) and not NO_STOCK_RE.search(_norm(r["name"])) \
                    and not min_order_short(_norm(r["name"]), r["price"]):
                cups = r["cups"]
                if isinstance(cups, float):  # 13.2L はそのまま、66.0L は 66L と表示する
                    cups = int(cups) if cups.is_integer() else round(cups, 3)
                base.setdefault(r["flavor"], []).append({**dict(r), "cups": cups, "per_cup": r["price"] / cups})
        for v in base.values():
            v.sort(key=lambda o: (o["per_cup"], o["price"]))
        if len(_CURRENT) > 2000:  # 別の DB・日付で何度も生成するとき（確認用）に増え続けないように
            _CURRENT.clear()
        _CURRENT[key] = base
    # per_unit＝表示用（price_unit あたり）。price / cups * scale（以前と同じ計算の順）
    return {fl: [{**o, "per_unit": o["price"] / o["cups"] * scale} for o in v] for fl, v in _CURRENT[key].items()}


_LOWS: dict = {}


def _lows(con, since: str) -> dict:
    """{カタログID: {商品ID: [(日付, その日の 1単位あたりの最安), …]}}。商品ごとに表を全部読むと遅いので、まとめて 1 回だけ
    集計して使い回す（DB に書き込みがあれば集計し直す）"""
    key = (id(con), con.total_changes, since)
    if _LOWS.get("key") != key:
        out: dict = {}
        for r in con.execute("SELECT s.catalog AS c, s.flavor AS f, d.date AS dt, MIN(1.0 * d.min_price / d.cups) AS v "
                             "FROM cap_daily d JOIN cap_series s ON s.id = d.series WHERE d.date >= ? "
                             "GROUP BY d.series, d.date ORDER BY d.date", (since,)):
            out.setdefault(r["c"], {}).setdefault(r["f"], []).append((r["dt"], r["v"]))
        _LOWS.update(key=key, data=out)
    return _LOWS["data"]


def _history(con, cid: str, fid: str, today: str, days=90) -> list[dict]:
    since = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=days)).strftime("%Y-%m-%d")
    return [{"date": d, "min_price": round(v, 1)} for d, v in _lows(con, since).get(cid, {}).get(fid, [])]


def _chart_pair(chart_svg, rows: list[dict], h: int = 160) -> str:
    """推移の図を、広い画面用（幅 680）と狭い画面用（600px 以下。幅 360・高さ 160）の 2 枚で返す。<figure class="diagram"> の中に置く。
    幅 680 の図をスマホの幅に縮めると、軸の数字が 5px ほどになり読めない（切り替えは site.py の CSS）"""
    return (chart_svg(rows, h=h, dec=1).replace('class="chart"', 'class="chart chart-pc"', 1)
            + chart_svg(rows, w=360, h=160, dec=1).replace('class="chart"', 'class="chart chart-sp"', 1))


def _trend_html(con, cat: dict, today: str, chart_svg, e, days=90) -> str:
    """一覧ページの「最安の推移」：見出し（groups）ごとに、その見出しの全商品の中での 1単位あたりの最安を日ごとに描く。
    交換目安（months）がある見出しは 1か月あたりで描く（カートリッジごとに使える期間が違うため）"""
    since = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=days)).strftime("%Y-%m-%d")
    rows = [{"date": d, "flavor": f, "v": v} for f, xs in _lows(con, since).get(cat["id"], {}).items()
            for d, v in xs if d <= today]
    if not rows:
        return ""
    fmap = {f["id"]: f for f in cat["items"]}
    pl, sc = cat["per_label"], cat["price_per"]
    first = min(r["date"] for r in rows)
    out = ""
    used = set()  # 見出しごとの単位。混ざるとき（交換目安の無い見出しがある）は、大見出しに単位を書かない
    drawn = 0  # グラフを描いた（2日分以上ある）見出しの数
    for g in cat["groups"]:
        fls = [f for f in cat["items"] if f["group"] == g["id"]]
        if not fls:
            continue
        monthly = bool(cat.get("month_label")) and all(f.get("months") for f in fls)
        best: dict = {}
        vals = []  # (日付, 商品, 値)
        for r in rows:
            fl = fmap.get(r["flavor"])
            if not fl or fl["group"] != g["id"]:
                continue
            v = r["v"] / fl["months"] if monthly else r["v"] * sc
            vals.append((r["date"], r["flavor"], v))
            if r["date"] not in best or v < best[r["date"]]:
                best[r["date"]] = v
        series = [{"date": dt, "min_price": round(best[dt], 1)} for dt in sorted(best)]
        if not series:
            continue
        ul = "1か月" if monthly else pl
        used.add(ul)
        head = f'<h3>{e(g["label"])}</h3>'
        if len(series) < 2:
            out += head + f'<p class="muted small">記録開始（{first[5:].replace("-", "/")}）から{len(series)}日分。2日分以上たまるとグラフを表示します。</p>'
            continue
        drawn += 1
        a, b = series[0]["min_price"], series[-1]["min_price"]
        # 途中で載せた商品があると、値段が変わっていなくても最安が下がって見える。変化率は、最初の日からある商品だけで出す
        d0, d1 = series[0]["date"], series[-1]["date"]
        old = {f for dt, f, _ in vals if dt == d0}
        added = len({f for _, f, _ in vals} - old)
        if added:
            same = [v for dt, f, v in vals if dt == d1 and f in old]
            note = f'途中から記録した {added} 商品を含む。' + (
                f'最初の日からある {len(old)} 商品だけで比べると {_pc(a)}円 → {_pc(round(min(same), 1))}円、{(round(min(same), 1) - a) / a * 100:+.1f}%'
                if same else "記録する商品が変わったため、変化率は出していません")
        else:
            note = f"{(b - a) / a * 100:+.1f}%"
        out += (head + f'<p class="small">{ul}あたりの最安：{d0[5:].replace("-", "/")} {_pc(a)}円 → '
                f'<b>{d1[5:].replace("-", "/")} {_pc(b)}円</b>（{note}）</p>'
                f'<figure class="diagram">{_chart_pair(chart_svg, series)}<figcaption>図：この見出しの全商品の中での、{ul}あたりの最安'
                f'（円・日ごと{"" if _single(cat) else "・まとめ買いを含む"}）。記録開始（{first[5:].replace("-", "/")}）から{len(series)}日分</figcaption></figure>')
    if not drawn:  # 全部の見出しが 2日分に満たないときは、節も目次の項目も出さない
        return ""
    return (f'<h2 id="trend">{used.pop() + "あたりの" if len(used) == 1 else ""}最安の推移</h2>'
            f'<p class="muted small">毎日の取得で記録した、見出しごとの最安（品質の確認を通った出品だけ）の推移です。'
            f'商品ごとの推移は、各商品のページにあります。</p>{out}')


def _verdict(hist: list[dict], unit: str, scale: float = 1) -> tuple[str, str]:
    if len(hist) < 7:
        return f"記録{len(hist)}日目（7日分たまると、普段の価格と比べます）", ""
    last30 = hist[-30:]
    cur, prev = last30[-1]["min_price"], [h["min_price"] for h in last30[:-1]]
    med = statistics.median(prev)
    span = "30日" if len(last30) >= 30 else f"記録した{len(last30)}日"  # 30 日分たまるまでは、実際の日数を書く
    if cur < min(prev):
        return f"{span}の最安値", "good"
    if cur < med * 0.97:
        return f"普段より安い（{span}の中央値 {_pc(med * scale)}円/{unit}）", "good"
    if cur > med * 1.03:
        return f"普段より高い（{span}の中央値 {_pc(med * scale)}円/{unit}）", "bad"
    return f"普段どおり（{span}の中央値 {_pc(med * scale)}円/{unit}）", ""


def _floor_note(hist: list[dict], unit: str, days: int = 90) -> str:
    """「今日の価格」の後ろに足す「・記録した底値 9.0円/g（12月20日）」。hist は表示の単位に換算済みのもの。
    7 日分たまるまでと、今日が底値（判定が「○日の最安値」）のときは足さない。底値が何日もあるときは一番新しい日。
    記録が days 日に満たないうちは、_verdict と同じく実際の日数を書く（「記録した14日の底値」）"""
    if len(hist) < 7:
        return ""
    low = min(h["min_price"] for h in hist[:-1])
    if hist[-1]["min_price"] < low:
        return ""
    d = max(h["date"] for h in hist[:-1] if h["min_price"] == low)
    span = "記録した" if len(hist) >= days else f"記録した{len(hist)}日の"
    return f"・{span}底値 {_pc(low)}円/{unit}（{int(d[5:7])}月{int(d[8:10])}日）"


def _qty(v, unit: str) -> str:
    """0.55L は 550ml、0.5kg は 500g、2L は 2L と書く（1L・1kg 未満は ml・g）"""
    if unit == "L" and v < 1:
        return f"{round(v * 1000)}ml"
    if unit == "kg" and v < 1:
        return f"{round(v * 1000)}g"
    return f"{int(v) if float(v).is_integer() else v}{unit}"


def _amt(v, unit: str) -> str:
    """表や文の「0.75kg分」を「750g分」と書く（kg の 1 未満だけ。ほかは今の書き方のまま）"""
    return f"{round(v * 1000)}g" if unit == "kg" and v < 1 else f"{v}{unit}"


def _per100(cat: dict, fl: dict, o: dict) -> str:
    """「100mLあたり 60.0円」（ml を書いた商品だけ。無ければ空）"""
    ml = fl.get("ml") or cat.get("ml")
    return f'100mLあたり {_pc(o["per_cup"] / ml * 100)}円' if ml else ""


def _single(cat: dict) -> bool:
    """1 つずつ買う物のカタログ（max_packs が 1）か。まとめ売りを比べないので、まとめ買い・買う量ごとの欄と文を出さない"""
    return cat.get("max_packs") == 1


def _flat(cat: dict) -> bool:
    """1 つずつ買う物で、どの商品も 1 つ＝1 単位（1台など）か。価格と「1台あたり」がいつも同じ値なので、値段は 1 回だけ書く"""
    return _single(cat) and cat["price_per"] == 1 and all(s["units"] == 1 and not s.get("loose") for f in cat["items"] for s in f["skus"])


def _old_model_html(cat: dict, cur: dict, new: dict, here: str, pre: str) -> str:
    """旧型と新型の今日の最安の差（商品の old_model）。比べるのは 1 つだけの出品どうし。here＝今いる商品ページの id（一覧は空）。
    pre＝商品ページのフォルダまでの相対パス。どちらかの出品が無い日は、差を出さずに無いことを書く。両方とも無ければ空"""
    from . import design
    from .site import e, yen
    om = new.get("old_model")
    old = next((f for f in cat["items"] if om and f["id"] == om["id"]), None)
    if not old:
        return ""

    def low(f):
        return next((o for o in cur.get(f["id"], []) if o["boxes"] == 1), None)

    def name(f):  # 出品が 1 件も無い日は商品ページが作られないので、リンクしない
        n = e(f["name"])
        return n if f["id"] == here or not cur.get(f["id"]) else f'<a href="{pre}{f["id"]}/index.html">{n}</a>'

    def price(o):
        return f'{yen(o["price"])}・{SHIP.get(o["shipping"], SHIP[1])[0]}'
    a, b = low(old), low(new)
    if not a and not b:
        return ""
    if a and b:
        if a["cups"] != b["cups"]:  # 量が違うと、値段の差は新旧の差にならない
            return ""
        d = b["price"] - a["price"]
        diff = f'より<b>{yen(abs(d))}{"安い" if d > 0 else "高い"}</b>です' if d else "と<b>同額</b>です"
        text = f'旧型の{name(old)}（{price(a)}）は、新型の{name(new)}（{price(b)}）{diff}。'
    else:
        (lab, f, o), (lab2, f2) = (("旧型", old, a), ("新型", new)) if a else (("新型", new, b), ("旧型", old))
        text = f'{lab}の{name(f)}は{yen(o["price"])}（{SHIP.get(o["shipping"], SHIP[1])[0]}）です。{lab2}の{name(f2)}は{"" if _single(cat) else f"1{_pack_word(cat, f2)}だけの"}出品が見つからないため、差は出していません。'
    asof = design.when([o["last_seen"] for o in (a, b) if o])
    return (f'<p><b>旧型と新型の今日の最安</b>：{text}<br><span class="muted small">{asof}。{"差に送料は含みません。" if a and b else ""}{e(om.get("note", ""))}'
            f'<a href="{e(om["source"])}" target="_blank" rel="noopener">出典（メーカー公式） ›</a></span></p>')


def _pack_word(cat: dict, fl: dict) -> str:
    """その商品の「1袋・1箱」の数え方（見出しの pack_word があればそれ、なければカタログの pack_word）"""
    g = next((g for g in cat["groups"] if g["id"] == fl["group"]), {})
    return g.get("pack_word") or cat["pack_word"]


COUNT_UNITS = ("本", "缶", "個", "枚")  # 数えるだけの単位


def _title_name(cat: dict, fl: dict) -> str:
    """商品ページの title に出す名前。検索では「ゴールドブレンド 120g 最安値」のように容量まで書かれるので、
    名前に数字が無い商品（1 ページに複数の容量を載せているもの）は、ページに載せている容量を足す。
    カタログの title_word は、その語が名前に入っていないときだけ前に足す（例：犬用 ちゅ～る）
    商品に title_name（公式の商品名から語を落としただけの、title 用の短い名前）があれば name の代わりに使う
    （h1・本文・description は name のまま。BACKLOG 0aim）"""
    name = fl.get("title_name") or fl["name"]
    if cat.get("title_word") and cat["title_word"] not in name:
        name = f'{cat["title_word"]} {name}'
    sizes = sorted({s["count"] for s in fl["skus"] if not s.get("loose")})
    if cat["unit"] in ("g", "kg", "mL", "ml", "L") and 1 <= len(sizes) <= 4 and not re.search(r"\d", unicodedata.normalize("NFKC", fl["name"])):
        u = cat["unit"]  # 容量が 3 つ以上なら、並べると title が長くなるので「1.6kg〜6.4kg」のように範囲で書く
        name += " " + (f"{sizes[0]:g}{u}〜{sizes[-1]:g}{u}" if len(sizes) >= 3 else "・".join(f"{x:g}{u}" for x in sizes))
    return name


ITEM_DESC_MAX = 120  # 商品ページの description がこの字数を超えるときだけ縮める（_item_desc）
ITEM_TITLE_MIN = 25  # 商品ページの title がこれより短いときだけ、カタログの title_kind を足す（site_check の TITLE_MIN と同じ）
ITEM_TITLE_MAX = 48  # 商品ページの title（サイト名を除く）がこの字数を超えるときだけ、下の順に縮める（BACKLOG 0aim）


def _item_title(cat: dict, fl: dict) -> str:
    """商品ページの title。長いときは、意味の変わらない所から縮める：
    1. 「Épure（エピュア）」のような、英字の名前の読みがなの括弧を外す（同じ名前の言い直し）
    2. 「最安値・100mLあたりの価格」の「の価格」を外す（検索の言い方「最安値」「100mLあたり」は残す）
    容量・入り数・香り・つめかえ用など、同じカタログの別商品と区別する語は消さない。
    短いとき（site_check の TITLE_MIN 25 字未満）は、カタログの title_kind（その商品の一般的な呼び名。例「乾電池」）を
    名前の後ろに足す（名前に入っていないときだけ。BACKLOG 0seo）"""
    tpl = cat["text"]["item_title"]
    name = _title_name(cat, fl)
    t = tpl.format(name=name)
    kind = cat.get("title_kind")
    if len(t) < ITEM_TITLE_MIN and kind and kind not in name:
        t = tpl.format(name=f"{name} {kind}")
    if len(t) > ITEM_TITLE_MAX:
        name = re.sub(r"(?<=[A-Za-z0-9À-ÿ:.!])[（(][ァ-ヴー・ｰ　 ]+[）)] ?", " ", name).strip()
        t = tpl.format(name=name)
    if len(t) > ITEM_TITLE_MAX:
        t = re.sub(r"(あたり)の価格$", r"\1", t)
    if len(t) > ITEM_TITLE_MAX:
        # 3. 括弧の中で、括弧の前にもう書いてある語を外す（例「替えノズル EW0987（替えノズル・2本入）」→「替えノズル EW0987（2本入）」）
        def _dedup(m: re.Match) -> str:
            head = t[:m.start()]
            parts = [x for x in m[2].split("・") if not (len(x) >= 2 and x in head)]
            return f"{m[1]}{'・'.join(parts)}{m[3]}" if parts else ""
        t = re.sub(r"([（(])([^（）()]+)([）)])", _dedup, t)
        # 4. 量の桁区切り（「1,000ml」→「1000ml」）
        t = re.sub(r"(?<![\d,])(\d{1,3}),(\d{3})(?=\s*(?:ml|mL|g|kg|L|l|枚|個|本)(?![a-zA-Z]))", r"\1\2", t)
    if len(t) > ITEM_TITLE_MAX:
        # 5. 「つめかえ用」「つけ替用」の「用」を外す（本体と区別する「つめかえ」は残す）
        t = re.sub(r"(つめかえ|詰め?替え?|つけかえ|つけ替え?|付け?替え?)用", r"\1", t)
    if len(t) > ITEM_TITLE_MAX:
        # 6. 量の数字の直前の「大容量」「大サイズ」を外す（量そのものは残る）
        t = re.sub(r"(?<=\s)(?:大容量|大サイズ)\s+(?=\d)", "", t)  # 「特大サイズ」「つめかえ用大サイズ」の中は外さない
    if len(t) > ITEM_TITLE_MAX:
        # 7. 「グリーンハーブの香り」→「グリーンハーブ」（香りの名前は残す）
        t = re.sub(r"(?<=[^\s（(・])の香り", "", t)
    if len(t) > ITEM_TITLE_MAX:
        # 8. 先頭のメーカー名「ユニ・チャーム」を外す（すぐ後ろのブランド名「デオシート」「デオサンド」などは残る）
        t = re.sub(r"^ユニ・チャーム\s+(?=\S)", "", t)
    if len(t) > ITEM_TITLE_MAX:
        # 9. 末尾の「・100mLあたり」などを外す（ユーザーの決定、2026-12-20。48 字以内のときは残す）
        t = re.sub(r"・[^・ ]+あたり(?:の価格)?$", "", t)
    if len(t) > ITEM_TITLE_MAX:
        # 10. 1kg 未満の「0.192kg」→「192g」（量は同じ。銀のスプーン 三ツ星グルメ しみ旨お魚仕立て の 51 字・49 字が 48 字以内に）
        t = re.sub(r"(?<![\d.])0\.(\d{1,3})kg\b", lambda m: f"{int(m[1].ljust(3, '0'))}g", t)
    return t


def _pack_label(cat: dict, fl: dict, sku: dict) -> str:
    if sku.get("loose") and sku["units"] == 1 and cat["unit"] in COUNT_UNITS:  # 1本・1缶が単位のもの（「1缶1本」とは書かない）
        return f"{cat['unit']}数は出品ごと" + sku.get("note", "")
    if sku.get("loose"):  # 1本ごとの JAN（本数は出品ごと）
        return f"1{cat['count_word']}{_qty(sku['units'], cat['unit'])}、本数は出品ごと" + sku.get("note", "")
    if sku["count"] == sku["units"] and cat["count_word"] == cat["unit"]:  # 1本＝1本分など
        return f"{_qty(sku['count'], cat['count_word'])}{'' if cat['unit'] == '台' else '入り'}" + sku.get("note", "") + fl.get("note", "")
    note = sku.get("note", "") + fl.get("note", "")
    # 2本パックの品（注記に「（1000mL×2本＝2L）」と中身が書いてある）は、「2個入り＝2.0L分（…）」と重ねず注記の中身だけにする
    if sku["count"] > 1 and (m := re.fullmatch(r"（([^（）]*[×X]%d本＝[^（）]*)）" % sku["count"], note)):
        return m.group(1)
    return f"{sku['count']}{cat['count_word']}入り＝{_amt(sku['units'], cat['unit'])}分" + note


def _intro(tpl: str, cat: dict, fl: dict, packs: str, pk: str) -> str:
    """1 件のページの導入文。1{pack}＝1{count_word}入りで注記も「（1個）」程度なら、「1個の中身：1個入り（1個）」と
    同じことを重ねるだけなので、その一文を省く（グラム数・型番などの注記があるときや、2個入りなどは残す）"""
    from .site import e
    text = tpl.format(name=e(fl["name"]), packs=e(packs), pack=pk)
    cw = cat["count_word"]
    plain = {"", f"（1{cw}）", f"（1{cw}入）", f"（1{cw}入り）", f"（1{pk}1{cw}）"}
    if (pk == cw and cw == cat["unit"] and fl["skus"]
            and all(s["count"] == 1 and s["units"] == 1 and not s.get("loose") and s.get("note", "") in plain for s in fl["skus"])
            and fl.get("note", "") in plain):
        text = text.replace(f"1{pk}の中身：<b>{e(packs)}</b>。", "")
    return text


# 一覧ページに載せる図（catalogs/<id>.json の hub_figure で名前を指定）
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


def _dolce_diagram() -> str:
    row1 = "".join(f'<circle cx="{14 + i * 33}" cy="50" r="12" class="b1"/>' for i in range(16))
    row2 = "".join(f'<circle cx="{14 + i * 33}" cy="140" r="12" class="{"b1" if i % 2 == 0 else "b3"}"/>' for i in range(16))
    return DIAGRAM.format(row1=row1, row2=row2)


FIGURES = {"dolce-two-unit": _dolce_diagram}


LAZY = ' loading="lazy" decoding="async"'


def _amazon_url(conf, kw: str) -> str:
    return "https://www.amazon.co.jp/s?" + urllib.parse.urlencode({"k": kw, "tag": conf["site"]["amazon_tag"]})


# お酒のページに必ず出す注意（BACKLOG 0sake）。カタログの "alcohol": true で、一覧・商品ページの価格より上と、ページの下に出す
ALCOHOL_TOP = '<p class="snote">お酒は20歳になってから。20歳未満の方の飲酒は法律で禁止されています。</p>'
ALCOHOL_BOTTOM = '<p>飲酒運転は絶対にやめましょう。妊娠中・授乳期の飲酒は、胎児・乳児の発育に悪影響を与えるおそれがあります。</p>'


# お酒のページにも Amazon・楽天（もしも経由）のリンクを置く。どちらもユーザーが 2026-12-17 に「置く」と決めた（BACKLOG 0sake）
def _rakuten(conf, kw: str, cls: str) -> str:
    return rakuten_link(conf, kw, cls, "楽天市場の価格と比べる")


NOT_RECORDED = "Amazon・楽天市場の価格は当サイトでは記録していません。ボタンから各サイトで確かめて比べてください"


def _amazon_cta(conf, cat: dict, fl: dict, e, explain: bool = True) -> str:
    """Amazon で現在の価格を見るボタン（価格は表示しない。規約上、Amazonの価格は記録・比較しない）。説明文は、1ページで 1 回目だけに付ける"""
    if not conf["site"].get("amazon_tag"):
        return ""
    nm = fl.get("amazon_name", fl["name"])  # 商品名に「（本数で売られている出品）」などが付くときの、Amazon の検索語
    base = cat["amazon_keyword"].format(name=nm)
    cw = cat["count_word"]
    sizes = sorted({s["count"] for s in fl["skus"]})
    size_links = " ".join(
        f'<a href="{e(_amazon_url(conf, f"{base} {c}{cw}"))}" target="_blank" rel="sponsored noopener">{_qty(c, cw)}入り</a>' for c in sizes)
    return (f'<div class="amzcta"><a class="amzbtn" href="{e(_amazon_url(conf, base))}" target="_blank" rel="sponsored noopener">'
            f'Amazonの価格と比べる（{e(cat.get("amazon_item_name", "{name}").format(name=nm))}） ›</a>'
            + _rakuten(conf, base, "rktbtn")
            + (f'<p class="small">Amazonをサイズで探す：{size_links}</p>' if len(sizes) > 1 else "")
            + (f'<p class="muted small">{NOT_RECORDED}（上の最安値はYahoo!ショッピングの価格です）。'
               'Amazonでは定期おトク便などで価格が変わることがあるため、購入前に商品ページでご確認ください。</p>' if explain else "") + '</div>')


def _amz_label(label: str) -> str:
    """catalogs の amazon_hub_label（「Amazonで○○を見る」）から、ボタンに出す名前（○○）を取り出す"""
    return re.sub(r"を見る$", "", re.sub(r"^Amazonで\s*", "", label)).strip()


def _amazon_hub(conf, cat: dict, e, explain: bool = True) -> str:
    """一覧ページの Amazon・楽天のボタン。説明文（Amazon の価格を記録していないこと・下の表は Yahoo! の価格）は、表の上の 1 回目だけに付ける"""
    if not conf["site"].get("amazon_tag"):
        return ""
    return (f'<div class="amzcta"><a class="amzbtn" href="{e(_amazon_url(conf, cat["amazon_hub_keyword"]))}" target="_blank" rel="sponsored noopener">'
            f'Amazonの価格と比べる（{e(_amz_label(cat["amazon_hub_label"]))}） ›</a>'
            f'{_rakuten(conf, cat["amazon_hub_keyword"], "rktbtn")}'
            + (f'<p class="muted small">{NOT_RECORDED}。下の表はYahoo!ショッピングの価格です。</p>' if explain else "") + '</div>')


def _amazon_mini(conf, cat: dict, fl: dict, e) -> str:
    """一覧の表の行ごとの、Amazon の価格と比べる小さなボタン（その商品の Amazon 検索）"""
    if not conf["site"].get("amazon_tag") or not cat.get("amazon_keyword"):
        return ""
    kw = cat["amazon_keyword"].format(name=fl.get("amazon_name", fl["name"]))
    return f'<a class="amzmini" href="{e(_amazon_url(conf, kw))}" target="_blank" rel="sponsored noopener">Amazonの価格と比べる ›</a> ' + _rakuten(conf, kw, "amzmini")


FINDER_MIN = 10  # 商品がこれ以上ある一覧ページにだけ、絞り込みの欄を出す
# 一覧の表の「商品」列を、入力した言葉で絞り込む（ひらがな・カタカナ・全角半角・大文字小文字は区別しない）。
# JS が動かない環境では欄を出さない（hidden のまま）
FINDER_JS = r"""<script>(function(){var b=document.getElementById("fbox");if(!b)return;b.hidden=false;
var q=document.getElementById("fq"),n=document.getElementById("fn"),ss=[].slice.call(document.querySelectorAll("section.ser"));
function z(t){return(t||"").normalize("NFKC").toLowerCase().replace(/[\u3041-\u3096]/g,function(c){return String.fromCharCode(c.charCodeAt(0)+96)}).replace(/[\s・]/g,"")}
ss.forEach(function(s){[].forEach.call(s.querySelectorAll("tbody tr"),function(r){var c=r.querySelector(".nm a");r.dataset.k=z(c?c.textContent:"")})});
function f(){var v=z(q.value),t=0,p=null;ss.forEach(function(s){var k=0;[].forEach.call(s.querySelectorAll("tbody tr"),function(r){var ok=!v||r.dataset.k.indexOf(v)>=0;r.hidden=!ok;if(ok)k++});s.hidden=!k;t+=k;if(k&&!p)p=s});
n.textContent="";if(!v)return;if(!t){n.textContent="見つかりません。言葉を短くしてみてください";return}
var a=document.createElement("a");a.href="#"+p.id;a.textContent=t+"件あります。表へ移動 ↓";n.appendChild(a)}
q.addEventListener("input",f)})();</script>"""


def _finder_html(toc: list, has_calc: bool, has_trend: bool, e) -> str:
    """一覧ページの上に置く「見出しへ飛ぶボタン」と「このページの商品を絞り込む」欄"""
    from .design import short_labels
    chips = [(f"#{t[0]}", f"{s}（{t[2]}）") for t, s in zip(toc, short_labels([t[1] for t in toc]))] if len(toc) > 1 else []
    chips += ([("#calc", "1か月の費用")] if has_calc else []) + ([("#trend", "最安の推移")] if has_trend else [])
    out = ('<nav class="subtoc" aria-label="このページの見出し">' + "".join(f'<a href="{h}">{e(t)}</a>' for h, t in chips) + '</nav>'
           if chips else "")
    if sum(t[2] for t in toc) >= FINDER_MIN:
        ex = "、".join(list(dict.fromkeys(re.split(r"[ 　（(×]", t[3])[0][:12] for t in toc))[:2])
        out += ('<div class="fbox" id="fbox" hidden><label for="fq">このページの商品を絞り込む</label>'
                f'<input id="fq" type="search" placeholder="商品名の一部（例：{e(ex)}）" autocomplete="off">'
                '<span id="fn" class="muted small" aria-live="polite"></span></div>')
    return out


def _calc_html(cat: dict, summary: list[dict], e) -> str:
    """1か月の費用の計算機（カタログの calc があるときだけ）。今日の 1単位あたりの最安（まとめ買いを含む）を
    ページに埋め込み、入力した1日の量 × 30日で計算する。JS が動かない環境では何も表示しない"""
    c = cat.get("calc")
    if not c or not summary:
        return ""
    u, pu, sc = cat["unit"], cat["price_unit"], cat["price_per"]
    rows = [{"n": s["fl"]["name"], "h": f'{s["fl"]["id"]}/index.html', "p": round(s["best"]["per_cup"], 2),
             "c": s["best"]["cups"], "y": s["best"]["price"], "b": s["best"]["boxes"], "k": s["pk"],
             # 最安がまとめ買いのとき、1パックで買う場合の1単位あたり（並べて出す）
             **({"q": round(s["box"]["per_cup"], 2)} if s["best"]["boxes"] > 1 and s["box"]["boxes"] == 1 else {})}
            for s in sorted(summary, key=lambda s: s["best"]["per_cup"])]
    data = json.dumps({"u": u, "pu": pu, "sc": sc, "r": rows}, ensure_ascii=False).replace("</", "<\\/")
    opts = "".join(f'<option value="{i}">{e(r["n"])}</option>' for i, r in enumerate(rows))
    return f"""<div class="summary" id="calc" hidden><b>1か月の費用を計算する（目安）</b>
<p><label for="cq">{e(c["label"])}</label> <input id="cq" type="number" inputmode="decimal" min="{c["step"]}" max="{c["max"]}" step="{c["step"]}" value="{c["default"]}" style="width:6em;padding:4px;font-size:1rem"> {e(u)}
<label for="cs" class="small">商品</label> <select id="cs" style="max-width:100%;padding:4px"><option value="">1か月が安い順（上位5件）</option>{opts}</select></p>
<ul id="cr"></ul>
<p class="muted small">※ 1か月＝30日、今日の{e(cat["per_label"])}あたりの最安（{"" if _single(cat) else "まとめ買いを含む・"}送料は含まない）で計算した目安です。価格は毎日変わります。</p></div>
<script type="application/json" id="cd">{data}</script>
<script>(function(){{var b=document.getElementById("calc"),q=document.getElementById("cq"),s=document.getElementById("cs"),o=document.getElementById("cr"),D=JSON.parse(document.getElementById("cd").textContent),u=D.u,pu=D.pu,sc=D.sc;b.hidden=false;
function y(v){{return Math.round(v).toLocaleString("ja-JP")+"円"}}
function esc(t){{return t.replace(/[&<>"]/g,function(c){{return{{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}}[c]}})}}
function f(){{var d=parseFloat(q.value);o.innerHTML="";if(!(d>0))return;var rs=s.value===""?D.r.slice(0,5):[D.r[+s.value]];
rs.forEach(function(r){{var li=document.createElement("li"),days=r.c/d;li.innerHTML='<a href="'+r.h+'">'+esc(r.n)+'</a>：<b>約'+y(r.p*d*30)+'/月</b>（'+(r.p*sc<100?(r.p*sc).toFixed(1):Math.round(r.p*sc).toLocaleString("ja-JP"))+'円/'+pu+'。最安の買い方は '+r.b+esc(r.k)+'・'+r.c+u+'分 '+y(r.y)+'で、約'+(days<1?days.toFixed(1):Math.floor(days))+'日分'+(r.q?'。1'+esc(r.k)+'ずつ買うなら約'+y(r.q*d*30)+'/月':'')+'）';o.appendChild(li)}})}}
q.addEventListener("input",f);s.addEventListener("change",f);f()}})();</script>
"""


def _genuine(con, conf, cat: dict, today: str) -> dict:
    """互換品のカタログ（"genuine_catalog"）で、商品ごとの純正品の今日の最安（1パックで買う場合）。{商品id: (純正のカタログ, 純正の商品, 出品)}
    商品の "genuine" に書いた純正品の id と比べる。純正品の値段が取れていない商品は入らない"""
    src = next((c for c in load_catalogs(conf) if c["id"] == cat.get("genuine_catalog")), None)
    if not src:
        return {}
    cur = _current(con, src["id"], today, src["price_per"])
    items = {f["id"]: f for f in src["items"]}
    out = {}
    for f in cat["items"]:
        offers = [o for o in cur.get(f.get("genuine"), []) if o["boxes"] == 1]
        if offers and f["genuine"] in items:
            out[f["id"]] = (src, items[f["genuine"]], offers[0])
    return out


def _diff_text(per_unit: float, genuine_per_unit: float) -> str:
    """互換品の単価と純正品の単価の差。「純正品より 120円（15%）安い」"""
    d = genuine_per_unit - per_unit
    if abs(d) < 0.05:
        return "純正品と同じ"
    return f'純正品より {_pc(abs(d))}円（{abs(d) / genuine_per_unit * 100:.0f}%）{"安い" if d > 0 else "高い"}'


def _around(xs: list, i: int, n: int) -> list:
    """xs の i 番目の次から、一周して n 個（自分は除く）。どの商品にも、ほかの商品のページからのリンクが付くように順に回す"""
    return [xs[(i + k) % len(xs)] for k in range(1, min(n, len(xs) - 1) + 1)]


# 商品名の中の容量・入り数（「2L」「600ml」「12枚入」「×24本」など）。これを除いた名前が同じなら、同じ商品の別サイズ
_SIZE_RE = re.compile(r"(?:[×xX*]\s*)?\d+(?:[.,]\d+)*\s*(?:mL|ml|ML|L|l|g|kg|G|KG|個|本|枚|錠|包|袋|缶|粒|杯|回分|m|cm|P|p|入り?|食|カプセル)"
                      r"(?![a-zA-Zぁ-ん])(?:入り?)?")


# 容量の数字の代わりに形・大きさで別サイズを表す語（「本体」と「つめかえ用」、「特大」、「Mサイズ」など）。前後が空白・括弧・・のときだけ
_FORM_RE = re.compile(r"(?<![^\s（(・、])(?:本体|ポンプ|(?:つめ|詰め?|つけ|付け?)(?:かえ|替え?)用?|超?特大|大容量|(?:S{1,3}|M|L{1,2}|XL)サイズ)(?![^\s）)・、])")


def _size_base(name: str) -> str:
    """商品名から容量・入り数・形（本体・つめかえ用・特大・Mサイズなど）を除いた名前（種類・メーカー・商品名）。
    容量・形の語が無ければ空（別サイズを探さない）"""
    n = unicodedata.normalize("NFKC", name)
    b = _FORM_RE.sub(" ", _SIZE_RE.sub(" ", n))
    if b == n:
        return ""
    b = re.sub(r"[（(]\s*[・、,\s]*[）)]", "", b)
    return re.sub(r"\s+", " ", b).strip()


def _amount(fl: dict) -> float:
    """その商品の 1 パックの量（カタログの単位。いちばん小さいパック）。別サイズの近さを比べる用。無ければ 0"""
    us = [s["units"] for s in fl.get("skus", []) if not s.get("loose") and s.get("units")]
    return float(min(us)) if us else 0.0


def _recall_mark(fl: dict) -> str:
    """「きょうの最安」のカードに小さく添えるリコールの一言（JAN がリコール情報と一致した商品だけ。なければ空）。
    製造期間が書かれていれば、対象がその期間の品だけだとわかるように期間も書く。くわしくは一覧の枠と商品ページ（recall.py）"""
    rs = recallm._hits([s["jan"] for s in fl["skus"]])
    if not rs:
        return ""
    m = re.search(r"製造(?:期間|時期)\s*[：:]\s*(\d{4}年[^\n]{1,30})", rs[0].get("target_info") or "")
    span = re.sub(r"^(\d{4}年)(.+[～〜~])\1", r"\1\2", m.group(1).strip()) if m else ""  # 同じ年なら 2 つ目の年を省く
    return (f"リコール対象は製造期間が{span}の品だけ" if m and len(rs) == 1
            else "リコール情報あり（対象かどうかは公式の案内で確認）")


def _sib_pick(sibs: list[dict], i: int, n: int = 8, sizes: int = 3) -> list[dict]:
    """商品ページの「ほかの商品」：同じ商品の別サイズ（_size_base が同じもの）を先頭に最大 sizes 件、
    残りは _around の順（次の商品から一周）で、合わせて n 件。別サイズが sizes 件より多いときは、量の近い順に選ぶ"""
    me = _size_base(sibs[i]["name"])
    same = [f for j, f in enumerate(sibs) if j != i and me and _size_base(f["name"]) == me]
    if len(same) > sizes and (q := _amount(sibs[i])):
        same.sort(key=lambda f: abs(math.log(_amount(f) / q)) if _amount(f) else math.inf)  # 同じ近さなら元の順
    same = same[:sizes]
    ids = {f["id"] for f in same}
    rest = [f for f in _around(sibs, i, n) if f["id"] not in ids]
    return (same + rest)[:n]


# 一覧ページの「同じメーカーのほかの商品」。カタログに maker の項目が無いので、about_label・card_title・hub_name に
# 書かれたメーカー名で判定する。複数のメーカーに当たるカタログ（お茶・水のようなメーカー横断の比較）は除く
MAKERS = ("小林製薬", "花王", "ライオン", "P&G", "ユニ・チャーム", "エステー", "アース製薬", "大王製紙", "日本製紙クレシア",
          "サントリー", "アサヒ", "キリン", "サッポロ", "サンスター", "パナソニック", "いなば", "味の素", "キッコーマン",
          "伊藤園", "ペットライン", "ミツカン", "はごろもフーズ", "UCC", "キユーピー", "カゴメ", "マルコメ", "永谷園", "明星",
          "東洋水産", "興和", "シャープ", "旭化成", "アイシア", "ネスレ", "宝酒造", "ニッカ", "デルモンテ", "大塚食品", "大塚製薬",
          "白鶴", "大関", "月桂冠", "本坊酒造", "東芝", "日清オイリオ", "日清製粉ウェルナ", "象印", "タイガー", "山善",
          "ティファール", "マクセル", "三菱電機", "エプソン", "キヤノン", "ブラザー", "ダイニチ", "白十字", "レック",
          "ロッテ", "王子ネピア", "クレハ", "オカモト", "東洋アルミ", "マルサンアイ")
# 社名がラベルに無いカタログ用の、銘柄→社名（公式サイト・カタログの記載で確かなものだけ）。
# ニッカは「ニッカ」のまま（アサヒのビール・飲料とはまとめない）。ニベアは販売元の「ニベア花王」（花王とバイヤスドルフの合弁）のまま、花王とはまとめない
BRAND_MAKER = (("マルちゃん", "東洋水産"), ("MARUCHAN", "東洋水産"), ("ビオレ", "花王"), ("キュレル", "花王"),
               ("キュキュット", "花王"), ("セグレタ", "花王"), ("ドルチェ グスト", "ネスレ"), ("ネスカフェ", "ネスレ"),
               ("宝焼酎", "宝酒造"), ("タカラ", "宝酒造"), ("松竹梅", "宝酒造"), ("一刻者", "宝酒造"), ("黒甕", "宝酒造"),
               ("サランラップ", "旭化成"), ("ジップロック", "旭化成"), ("トロピカーナ", "キリン"), ("ビューティープロ", "日本ペットフード"),
               ("ニベア", "ニベア花王"),
               # 日清食品・日清オイリオ・日清製粉ウェルナは別の会社。ラベルの「日清」は日清食品で、下の油の銘柄（各カタログの説明に
               # 日清オイリオと記載）に当たるときは、短い「日清」の当たりを外す（_maker_of）
               ("日清", "日清食品"), ("日清キャノーラ", "日清オイリオ"), ("日清こめ油", "日清オイリオ"),
               ("日清 純正ごま油", "日清オイリオ"), ("BOSCO", "日清オイリオ"),
               # KINCHO（大日本除虫菊）。ラベルには「金鳥」か「KINCHO」と書いてある
               ("金鳥", "KINCHO"), ("KINCHO", "KINCHO"),
               # カタログの説明・注記に販売元が書いてあるもの（カルピスはアサヒ飲料、よかいちは宝酒造。公式サイトの商品一覧でも確認）
               ("カルピス", "アサヒ"), ("よかいち", "宝酒造"), ("ルンバ", "アイロボット"),
               # 生理用品・紙おむつ・洗剤の銘柄（ラベルに社名が無いカタログが増えても当たるように。各社の公式サイトの商品一覧の銘柄）。
               # 「ソフィーナ」（花王の化粧品）を先に置き、中の「ソフィ」の当たりを外す。「ナチュラル」に当たらないよう、ナチュラは「ナチュラ さら肌」で
               ("ソフィーナ", "花王"), ("ソフィ", "ユニ・チャーム"), ("ムーニー", "ユニ・チャーム"), ("マミーポコ", "ユニ・チャーム"),
               ("チャームナップ", "ユニ・チャーム"), ("エリス", "大王製紙"), ("ナチュラ さら肌", "大王製紙"), ("グーン", "大王製紙"),
               ("メリーズ", "花王"), ("ロリエ", "花王"), ("パンパース", "P&G"), ("アリエール", "P&G"), ("レノア", "P&G"),
               ("ファブリーズ", "P&G"),
               # バスクリン（会社）は 2026 年にアース製薬が吸収合併（アース製薬の公式サイトの沿革）。バスクリン・きき湯はアース製薬にまとめる
               ("バスクリン", "アース製薬"),
               # お酒の銘柄（各社の公式サイトの社名で確認。2026-12）。鍛高譚は公式サイトで製造元の社名を確かめられないので入れない
               ("白鹿", "辰馬本家酒造"), ("いいちこ", "三和酒類"), ("JINRO", "眞露"), ("菊正宗", "菊正宗酒造"), ("霧島", "霧島酒造"),
               ("黄桜", "黄桜"), ("メルシャン", "メルシャン"), ("日本盛", "日本盛"), ("オリオン", "オリオンビール"),
               ("沢の鶴", "沢の鶴"), ("雲海", "雲海酒造"), ("よなよなエール", "ヤッホーブルーイング"),
               # 名前の前の部分が同じでも別の会社のもの。味の素AGF（コーヒー）は味の素とは別の会社（味の素AGF の公式サイトの会社概要）。
               # 「味の素」「AGF」の当たりは長い「味の素AGF」の中なので外れる（_maker_of）。サッポロ一番はサンヨー食品の袋麺で、
               # サッポロビールの商品ではない（サンヨー食品の公式サイトの商品一覧。/maker/sapporo/ は makers.KEEP_MIN で残す）
               ("味の素AGF", "味の素AGF"), ("AGF", "味の素AGF"), ("サッポロ一番", "サンヨー食品"),
               # ライオンペット（ライオンのグループ会社）のペット用品。銘柄は公式サイト（lion-pet.co.jp の商品一覧）で確認。2027-01。
               # ラベルに「ライオン」とだけ書かれていても、これらの銘柄があればライオンペットにする（PARENT_MAKER）
               ("ライオンペット", "ライオンペット"), ("ペットキレイ", "ライオンペット"), ("ニオイをとる砂", "ライオンペット"),
               ("シュシュット", "ライオンペット"), ("PETKISS", "ライオンペット"), ("クイック＆リッチ", "ライオンペット"))
# グループ会社 → 親会社。両方の当たりがあるときはグループ会社にする（「ライオン ニオイをとる砂」はライオンペット）
PARENT_MAKER = {"ライオンペット": "ライオン"}
# 複数のメーカーの商品を並べる比較（社名・銘柄が 1 つしか書かれていなくても除く）
MULTI_MAKER = ("ワンダ", "ドトール", "クリンスイ", "ブリタ", "トレビーノ", "ディ・チェコ",
               "エコリカ")  # エコリカ＝リサイクルインク（本体メーカーの品ではないので、キヤノンにまとめない）


def _maker_of(c: dict) -> str:
    t = c.get("about_label", "") + c.get("card_title", "") + c.get("hub_name", "")
    if any(m in t for m in MULTI_MAKER):
        return ""
    toks = [(m, m) for m in MAKERS if m in t] + [(b, mk) for b, mk in BRAND_MAKER if b in t]
    # 長い名前に含まれる短い名前の当たり（「日清キャノーラ」の中の「日清」など）は外す
    hits = {mk for tk, mk in toks if not any(tk != o and tk in o for o, _ in toks)}
    hits -= {PARENT_MAKER[h] for h in hits if h in PARENT_MAKER}
    return hits.pop() if len(hits) == 1 else ""


_CAT_LOW: dict = {}


def _cat_low(con, c: dict, today: str) -> str:
    """カタログのきょうの最安（1個で買う場合の単価のいちばん安い商品。一覧のカードと同じ値）を「1杯 23.4円〜」の形で。
    データが無ければ空。カタログごとに 1 回だけ計算して使い回す"""
    key = (id(con), today, c["id"])
    if key not in _CAT_LOW:
        ids = {f["id"] for f in c.get("items", [])}
        boxes = [next((o for o in os_ if o["boxes"] == 1), os_[0])
                 for fid, os_ in _current(con, c["id"], today, c.get("price_per", 1)).items() if fid in ids and os_]
        b = min(boxes, key=lambda o: o["per_cup"]) if boxes else None
        _CAT_LOW[key] = f'{c.get("per_label") or "1" + c.get("price_unit", "")} {_pc(b["per_unit"])}円〜' if b else ""
    return _CAT_LOW[key]


def _maker_links(conf, cat: dict, e, skip: set, con=None, today: str = "") -> str:
    """同じメーカーのほかのカタログへのリンク（最大 6 件、同じ売り場を先に）。同じ種類のリンク（skip）と重ねない。
    お酒のページからはお酒だけ、お酒でないページからはお酒でないものだけ。con があれば各カタログのきょうの最安単価を添える"""
    mk = _maker_of(cat)
    if not mk:
        return ""
    live = conf.get("_live", set())
    xs = [c for c in load_catalogs(conf) if c["id"] != cat["id"] and c["id"] in live and c["id"] not in skip
          and bool(c.get("alcohol")) == bool(cat.get("alcohol")) and _maker_of(c) == mk]
    xs.sort(key=lambda c: c.get("section") != cat.get("section"))
    from .makers import path_of  # makers が capsules を読み込むので、ここで読み込む
    mp = path_of(conf, mk)
    kall = f'<p class="kall"><a href="../{mp}index.html">{e(mk)}の商品をすべて見る ›</a></p>' if mp else ""
    if not xs:  # 同じメーカーの商品がみな同じ種類のリンク（skip）に入っていても、メーカーのページへのリンクは出す
        return kall
    def low(c):
        v = _cat_low(con, c, today) if con is not None else ""
        return f'<span>{e(v)}</span>' if v else ""
    return (f'<h2>{e(mk)}のほかの商品の最安値</h2><ul class="mxs sibs">'
            + "".join(f'<li><a href="../{c["dir"]}/index.html">{e(c["hub_name"])}{low(c)}</a></li>' for c in xs[:6]) + '</ul>' + kall)


def _related(conf, cat: dict, e, con=None, today: str = "") -> str:
    """一覧ページの下に出す、同じ種類（config の sections[].subs）のほかのシリーズへのリンクと、同じメーカーのほかの商品へのリンク"""
    return _related_sub(conf, cat, e, con, today) + _maker_links(conf, cat, e, _sub_ids(conf, cat), con, today)


def _sub_ids(conf, cat: dict) -> set:
    g = next((g for g in conf.get("groups", []) if g["id"] == cat["group"]), {})
    s = next((s for s in g.get("sections", []) if s["id"] == cat.get("section")), {})
    sub = next((x for x in s.get("subs", []) if cat["id"] in x["ids"]), None)
    return set(sub["ids"]) | set((sub.get("also") or {}).get("ids", [])) if sub else set()


def _related_sub(conf, cat: dict, e, con=None, today: str = "") -> str:
    """同じ種類（config の sections[].subs）のほかのシリーズへのリンク。con があれば各カタログのきょうの最安単価を添える"""
    live = conf.get("_live", set())
    g = next((g for g in conf.get("groups", []) if g["id"] == cat["group"]), {})
    s = next((s for s in g.get("sections", []) if s["id"] == cat.get("section")), {})
    sub = next((x for x in s.get("subs", []) if cat["id"] in x["ids"]), None)
    if not sub:
        return ""
    byid = {c["id"]: c for c in load_catalogs(conf)}
    ids = [i for i in sub["ids"] if i in byid and (i in live or i == cat["id"])]
    xs = _around(ids, ids.index(cat["id"]), 12)
    also = sub.get("also") or {}  # 本体 ↔ 替えの部品（config の subs[].also＝{"name": 見出し, "ids": [カタログ id]}）
    ys = [i for i in also.get("ids", []) if i in byid and i in live]
    if not xs and not ys:
        return ""
    def low(c):
        v = _cat_low(con, c, today) if con is not None else ""
        return f'<span>{e(v)}</span>' if v else ""
    def block(head, ids_):
        return (f'<h2>{e(head)}</h2><ul class="mxs sibs">'
                + "".join(f'<li><a href="../{byid[i]["dir"]}/index.html">{e(byid[i]["hub_name"])}{low(byid[i])}</a></li>' for i in ids_) + '</ul>') if ids_ else ""
    return block(also.get("name", ""), ys) + block(f'ほかの{re.sub(r"（.*?）", "", sub["name"])}の最安値', xs)


_DESC_PRICE = re.compile(r"(?:1\{pack\}なら)?今日は[^。]*?\{per\}円[^。]*?から。")
_DESC_COMPARE = re.compile(r"の最安値を[^。「」]*?あたりで比較。")


def _same_qty(name: str, amount: str) -> bool:
    """商品名に書かれた量が 1 つだけで、amount（「1L分」など）と単位違いの同じ量か（1000ml＝1L、1000g＝1kg）"""
    base = {"ml": ("ml", 1), "l": ("ml", 1000), "g": ("g", 1), "kg": ("g", 1000)}
    qs = [(base[u.lower()][0], round(float(n) * base[u.lower()][1], 3))
          for n, u in re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(k?g|m?l)(?![a-z])", f"{name} {amount}", re.I)]
    return len(qs) == 2 and qs[0] == qs[1]


SHOP_DESC_MAX = 23  # description に書く店名の字数の上限（_shop_short）


def _shop_short(name: str) -> str:
    """description に書く店名。長いときだけ、括弧書き（【公式】・(直送品グループ1) など）→ 末尾の「Yahoo!店」「ヤフーショッピング店」「Online-Y-store」の順に外す。
    それでも SHOP_DESC_MAX 字を超える店名は、途中で切ると別の店に読めるので空を返す（店名の文を出さない）"""
    s = re.sub(r"\s+\S*休業$", "", re.sub(r"\s+", " ", name).strip()) or name  # 「A1ショップ 土日・祝日…休業」の休業日の案内は、店名ではない
    if len(s) > SHOP_DESC_MAX:
        s = re.sub(r"[【［\[(（～〜][^】］\])）～〜]*[】］\])）～〜]", "", s).strip() or s
    if len(s) > SHOP_DESC_MAX:
        s = re.sub(r"[\s\-－]*(?:Yahoo!?|ヤフー|Y!)\s*(?:ショッピング)?\s*(?:店|支店|ストア|ショップ)?$", "", s, flags=re.I).strip() or s
        s = re.sub(r"[\s\-]*(?:Online[\s\-]*)?Y[\s\-]*store$", "", s, flags=re.I).strip() or s
    return s if len(s) <= SHOP_DESC_MAX else ""


def _desc_sizes(cat: dict, fl: dict, offers: list[dict]) -> list[tuple[str, dict]]:
    """中身の量が複数ある商品の、量ごとの「1個で買う最安」（量の小さい順）。量が 1 つ、または 1 個売りが 2 つの量で取れていなければ空"""
    sizes: dict = {}
    for s in fl["skus"]:
        if not s.get("loose"):
            sizes.setdefault(float(s["units"]), s["count"])
    out = []
    for units, count in sorted(sizes.items()):
        o = next((o for o in offers if o["boxes"] == 1 and abs(float(o["cups"]) - units) < 1e-6), None)
        if o:
            out.append((_qty(count, cat["count_word"]), o))
    return out if len(out) >= 2 else []


def _item_desc(cat: dict, fl: dict, box: dict, pk: str, today: str, offers: list[dict] | None = None) -> str:
    """商品ページの説明文。検索結果に出るので、カタログの「今日は○円/100gから。」を、日付・値段・量・送料・いちばん安い店のわかる文に置き換える。
    中身の量が複数ある商品（80g・120g など）は、量ごとの 1 個の最安を並べる（検索は「120g 最安値」のように量まで書かれる）"""
    per, amount = _pc(box["per_unit"]), _qty(box["cups"], cat["unit"]) + "分"
    price = f'{box["price"]:,}'
    # 商品名に同じ量（「24本」など）が 1 つだけ書いてあれば、括弧の中の「24本分」は重複なので外す。
    # 「750g・1.7kg・2.9kg」のように名前に量が複数あるときは、どの量が最安かを残す
    m = re.fullmatch(r"([\d.]+)(\D+)分", amount)
    if m:
        fam = {"g": "k?g", "kg": "k?g", "ml": "m?l", "l": "m?l"}.get(m[2].lower(), re.escape(m[2]))
        qs = re.findall(r"(?<![\d.])([\d.]+)\s*(?:" + fam + r")(?![a-z])", fl["name"], re.I)
        if qs == [m[1]] and re.search(r"(?<![\d.])" + re.escape(m[1] + m[2]), fl["name"], re.I):
            amount = ""
    inner = "・".join([*([amount] if amount else []), *([f'{per}円/{cat["price_unit"]}'] if per != price else []), SHIP.get(box["shipping"], SHIP[1])[0]])
    day = f'{int(today[5:7])}月{int(today[8:10])}日'
    sn = _shop_short(box.get("shop") or "")
    shop = f'いちばん安い店は{sn}。' if sn else ""
    sizes = _desc_sizes(cat, fl, offers or []) if box["boxes"] == 1 else []
    if sizes:
        ships = {o["shipping"] for _, o in sizes}
        tail = f'1{pk}' + (f'・{SHIP.get(ships.pop(), SHIP[1])[0]}' if len(ships) == 1 else "")
        s = f'{day}の最安は' + "・".join(f'{q} {o["price"]:,}円' for q, o in sizes) + f'（{tail}）。'
    else:
        s = f'{day}の最安は{price}円（{inner}）。'
    s += shop
    tpl = _DESC_PRICE.sub(lambda m: s.replace("{", "{{").replace("}", "}}"), cat["text"]["item_desc"], count=1)
    if per != price and tpl != cat["text"]["item_desc"]:
        # 同じ文に単価が出るので、テンプレートの「…の最安値を1本あたりで比較。」は「…の最安値。」で足りる
        tpl = _DESC_COMPARE.sub("の最安値。", tpl, count=1)
    d = tpl.format(name=fl["name"], per=per, pack=pk)
    # 数え方が「セット」の見出し（例：水の 2 箱セット）では、テンプレートの「何{pack}セット」が「何セットセット」になるので 1 つにする
    d = d.replace("セットセット", "セット")
    # 検索結果で切れない長さ（ITEM_DESC_MAX 字）を超えるときだけ、内容を変えずに縮める：
    # 末尾の「…のどれが安いか、送料無料の最安もわかります。」→「…の比較、送料無料の最安も掲載。」、
    # まだ長ければ、日付の文の直前の「の最安値。」「の最安値を1個あたりで比較。」（すぐ後の「最安は○円（1個分…」と重なる）を外し、
    # 商品名の「1000ml」と同じ量の「1L分」を外し、最後に「1個と何個セットの比較、送料無料の最安も掲載。」→「何個セット・送料無料の最安も比較。」
    if len(d) > ITEM_DESC_MAX:
        d = re.sub(r"のどれが安いか、送料無料の最安もわかります。$", "の比較、送料無料の最安も掲載。", d)
    if len(d) > ITEM_DESC_MAX:
        d = re.sub(r"の最安値(?:を[^。「」]*?比較)?。(?=\d+月\d+日の最安は)", "。", d, count=1)
    if len(d) > ITEM_DESC_MAX and amount and _same_qty(fl["name"], amount):
        d = d.replace(f"円（{amount}・", "円（", 1)
    if len(d) > ITEM_DESC_MAX:
        d = re.sub(r"(?<=。)1\D{1,2}と([^。、]+)の比較、送料無料の最安も掲載。$", r"\1・送料無料の最安も比較。", d)
    # 店名の文を足したぶん、まだ長ければ：末尾の「送料無料の最安…」の文を「まとめ買い・送料無料の最安も比較。」に、それでも長ければ末尾の文を外し、
    # 最後に店名の文を外す（日付・量ごとの値段は残す）
    if len(d) > ITEM_DESC_MAX:
        d = re.sub(r"(?<=。)[^。]*送料無料の最安[^。]*。$", "まとめ買い・送料無料の最安も比較。", d)
    if len(d) > ITEM_DESC_MAX:
        d = re.sub(r"(?<=。)[^。]*送料無料の最安[^。]*。$", "", d)
    if len(d) > ITEM_DESC_MAX:
        d = re.sub(r"いちばん安い店は[^。]*。", "", d, count=1)
    return d


def _size_lines(cat: dict, fl: dict, offers: list[dict], box: dict, pk: str) -> list[tuple[str, dict]]:
    """1 ページに複数の容量を載せている商品の「120g入りを1個で買うなら」。検索では容量まで書かれるので、どの容量にも答えを出す。
    先頭の「1個で買うなら一番安い」と同じ出品の容量は除く"""
    sizes: dict = {}
    for s in fl["skus"]:
        if not s.get("loose"):
            sizes.setdefault(float(s["units"]), s["count"])
    if len(sizes) < 2:
        return []
    out = []
    for units, count in sorted(sizes.items()):
        o = next((o for o in offers if o["boxes"] == 1 and abs(float(o["cups"]) - units) < 1e-6), None)
        if o and o is not box:
            out.append((f'{_qty(count, cat["count_word"])}入りを1{pk}で買うなら', o))
    return out


def _product_ld(cat: dict, fl: dict, offers: list[dict], box: dict, img: str, desc: str = "") -> dict | None:
    """商品ページの構造化データ。同じ量（box と同じ本数・個数）の出品だけをまとめる（量の違う出品の値段を混ぜると、最安値が別の物の値段になる）。
    お酒は、広告・検索の扱いが制限されることがあるので付けない。
    プライスログは売り手ではないので、価格は AggregateOffer（価格の幅）で出す（販売者のリスティングの対象にしない。送料・返品の方針は書かない）。
    gtin13 は、その量の公式の JAN が 1 つに決まるときだけ（Search Console「グローバル ID が指定されていません」への対応、2026-12-20）"""
    if cat.get("alcohol"):
        return None
    same = [o for o in offers if o["cups"] == box["cups"]]
    prices = [o["price"] for o in same]
    jans = {s["jan"] for s in fl["skus"] if not s.get("loose") and abs(float(s["units"]) - float(box["cups"])) < 1e-6}
    return {"@context": "https://schema.org", "@type": "Product", "name": f'{fl["name"]}（{_qty(box["cups"], cat["unit"])}分）',
            **({"image": img} if img else {}), **({"description": desc} if desc else {}),
            **({"gtin13": next(iter(jans))} if len(jans) == 1 and len(next(iter(jans))) == 13 else {}),
            "offers": {"@type": "AggregateOffer", "lowPrice": min(prices), "highPrice": max(prices), "offerCount": len(same), "priceCurrency": "JPY"}}


def _hub_item_list(conf, cat: dict, summary: list[dict], n: int = 10) -> dict | None:
    """カタログの一覧ページの ItemList（JSON-LD）：単位あたりの安い順の商品ページ n 件（URL と名前だけ。評価・レビューは付けない）。
    noindex の商品ページ（出品が THIN_OFFERS 件以下）は入れない。お酒は商品ページの Product と同じく付けない"""
    base = conf["site"].get("base_url", "").rstrip("/")
    ys = sorted([s for s in summary if s.get("box") and s["n"] > THIN_OFFERS], key=lambda s: s["box"]["per_cup"])[:n]
    if cat.get("alcohol") or not base or len(ys) < 2:
        return None
    return {"@context": "https://schema.org", "@type": "ItemList", "name": f'{cat["hub_name"]}（単位あたりの安い順）',
            "itemListOrder": "https://schema.org/ItemListOrderAscending", "numberOfItems": len(ys),
            "itemListElement": [{"@type": "ListItem", "position": i, "url": f'{base}/{cat["dir"]}/{s["fl"]["id"]}/', "name": s["fl"]["name"]}
                                for i, s in enumerate(ys, 1)]}


def _compat_item_list(conf, cat: dict, summary: list[dict]) -> dict | None:
    """品番の対応表ページ（build_compat）の ItemList（JSON-LD）：表に出てくる交換品の商品ページを、表に出てくる順に重複なく（URL と名前だけ。
    評価・レビューは付けない）。_hub_item_list と同じく、noindex の商品ページ（出品が THIN_OFFERS 件以下）・今日の出品が無い商品とお酒は入れない"""
    base = conf["site"].get("base_url", "").rstrip("/")
    best = {s["fl"]["id"]: s for s in summary if s.get("box") and s["n"] > THIN_OFFERS}
    ids = [f for f in dict.fromkeys(f for sec in cat["compat"]["sections"] for r in sec["rows"] for f in r["items"]) if f in best]
    if cat.get("alcohol") or not base or len(ids) < 2:
        return None
    return {"@context": "https://schema.org", "@type": "ItemList", "name": cat["compat"]["h1"], "numberOfItems": len(ids),
            "itemListElement": [{"@type": "ListItem", "position": i, "url": f'{base}/{cat["dir"]}/{f}/', "name": best[f]["fl"]["name"]}
                                for i, f in enumerate(ids, 1)]}


THIN_OFFERS = 2  # 出品がこの件数以下の商品ページは noindex・サイトマップから外す（URL は変えない。3 件以上に戻れば自動で戻る。BACKLOG 0aim）


FREE_SHARE = 0.5  # 送料別の出品がこの割合以上のカタログで、サイズ別の一覧に「送料無料だけで見た最安」を 1 行出す


def _free_line(summary: list[dict], shown: list[dict], pu: str, detail, e) -> str:
    """サイズ別の一覧（design.sizes）の下の 1 行：送料無料の出品だけで見た最安。
    出すのは、送料別（条件付きを除く）の出品が半分以上・並べた中で一番安い出品が送料無料でない・送料無料の出品がある、のすべてを満たすとき。
    その送料無料の最安が、サイズ別の行にもう出ているときは重ねて出さない"""
    offers = [(o, s) for s in summary for o in s["offers"]]
    if not offers or not shown or sum(1 for o, _ in offers if o["shipping"] not in (2, 3)) < FREE_SHARE * len(offers):
        return ""
    if min(shown, key=lambda o: o["per_cup"])["shipping"] == 2:
        return ""
    fr = min(((o, s) for o, s in offers if o["shipping"] == 2), key=lambda x: (x[0]["per_cup"], x[0]["price"]), default=None)
    if not fr or any(fr[0] is o for o in shown):
        return ""
    o, s = fr
    return (f'<p class="small">送料無料の出品だけで見ると、一番安いのは <b>{_pc(o["per_unit"])}円/{e(pu)}</b>'
            f'（<a href="{s["fl"]["id"]}/index.html">{e(s["fl"]["name"])}</a>{detail(o)}）。上の最安は送料別です。</p>')


def _spec_table(text: str) -> str:
    """説明文の中の仕様の表（<table class="list">）に、狭い画面用の印を付ける。各マスに列の見出し（data-l）を持たせ、
    スマホでは 1 商品を 1 枚のカードにして横スクロールなしで読めるようにする（design.py の .list.sptb）。PC 幅の表示は変わらない"""
    def one(m):
        heads = [re.sub(r"<[^>]+>", "", h) for h in re.findall(r"<th[^>]*>(.*?)</th>", m.group(0), re.S)]

        def tr(r):
            it = iter(heads)
            return re.sub(r"<td(?=[ >])", lambda _: f'<td data-l="{next(it, "")}"', r.group(0))
        return re.sub(r"<tr>.*?</tr>", tr, m.group(0).replace('class="list"', 'class="list sptb"', 1), flags=re.S)
    return re.sub(r'<table class="list">.*?</table>', one, text, flags=re.S)


def _got(offers: list[dict], updated: str) -> str:
    """そのページに出している出品の価格を取った日時（例「12/21 12:51」「12/21 05:47〜12/21 07:01」）。
    updated（サイトを作り直した時刻）は、価格を取った時刻より数時間あとのことがあるので「取得時点」には使わない"""
    from . import design
    return design.when([o["last_seen"] for o in offers]).removesuffix(" 時点").removesuffix(" に取得") or updated


def build_pages(con, conf, cat: dict, today: str, updated: str, write) -> list[dict]:
    from . import design, models
    from .site import TORI_RE, _hoist_labels, _tori, changed_on, keep_tori, chart_svg, e, group_trail, page, yen  # _tori：出品名に取り寄せとあれば店名の横に小さな印（家電側と同じ判定・文言）
    cid, d, u, pk, cw, tx = cat["id"], cat["dir"], cat["unit"], cat["pack_word"], cat["count_word"], cat["text"]
    pu, pl = cat["price_unit"], cat["per_label"]
    alc_top, alc_bottom = (ALCOHOL_TOP, ALCOHOL_BOTTOM) if cat.get("alcohol") else ("", "")
    cur = _current(con, cid, today, cat["price_per"])
    if not cur:
        return []
    fmap = {f["id"]: f for f in cat["items"]}
    genuine = _genuine(con, conf, cat, today)
    flat = _flat(cat)
    summary = []

    def sub100(fl, o):
        """表の単価の下に小さく出す「100mLあたり」"""
        x = _per100(cat, fl, o)
        return f'<div class="muted small">{x}</div>' if x else ""

    def buy(o, label="販売ページへ"):
        return f'<a class="buy sm" href="{e(o["url"])}" target="_blank" rel="sponsored noopener">{label} ›</a>'

    def pic(url, size, cls="", alt=""):
        """商品の写真（Yahoo!ショッピングの出品の画像）。無いときは同じ大きさの空き枠。alt を渡すのはページの主役の写真だけ（すぐ読み込む）"""
        c = f' class="{cls}"' if cls else ""
        if url:
            return f'<img{c} src="{e(url)}" alt="{e(alt)}" width="{size}" height="{size}"{"" if alt else LAZY}>'
        return f'<div class="noimg{" " + cls if cls else ""}" style="width:{size}px;height:{size}px"></div>'

    def ship(o):
        lab, cls = SHIP.get(o["shipping"], SHIP[1])
        return f'<span class="badge {cls}">{lab}</span>'

    # 商品ページどうしのリンク：見出し（味・サイズなど）の順に並べ、次の 8 つを出す
    gorder = {g["id"]: i for i, g in enumerate(cat["groups"])}
    sibs = sorted([f for f in cat["items"] if cur.get(f["id"])], key=lambda f: gorder.get(f["group"], 99))
    # 同じメーカーのページ（/maker/）へのリンク。一覧ページの「〇〇の商品をすべて見る」と同じ判定（0seo (1)：同じメーカーへのリンク）
    from .makers import path_of  # makers が capsules を読み込むので、ここで読み込む
    _mk = _maker_of(cat)
    _mp = path_of(conf, _mk) if _mk else ""
    mk_link = f'<p class="kall"><a href="../../{_mp}index.html">{e(_mk)}の商品をすべて見る ›</a></p>' if _mp else ""

    def sib_html(fid):
        # リンク先は検索に出す商品ページだけ（出品が THIN_OFFERS 件以下の noindex のページは一覧からたどれるので、ここには出さない）
        pool = [f for f in sibs if f["id"] == fid or len(cur[f["id"]]) > THIN_OFFERS]
        i = next(i for i, f in enumerate(pool) if f["id"] == fid)
        xs = _sib_pick(pool, i)
        if not xs:
            return mk_link

        def per(f):
            os_ = cur[f["id"]]
            return _pc(next((o for o in os_ if o["boxes"] == 1), os_[0])["per_unit"])
        return (f'<h2>{e(cat["hub_name"])}のほかの商品</h2><ul class="mxs sibs">'
                + "".join(f'<li><a href="../{f["id"]}/index.html">{e(f["name"])}<span>{per(f)}円/{pu}</span></a></li>' for f in xs)
                + f'</ul><p class="small"><a href="../index.html">{e(cat["hub_name"])}をすべて比べる ›</a></p>' + mk_link)

    for fid, offers in cur.items():
        fl = fmap.get(fid)
        if not fl:  # カタログから外した商品
            continue
        pk = _pack_word(cat, fl)
        best = offers[0]
        singles = [o for o in offers if o["boxes"] == 1]
        box = singles[0] if singles else best  # 1箱で買う場合の、1杯あたり最安
        bulk = best if best["boxes"] > 1 and best["per_cup"] < box["per_cup"] else None
        one = box["boxes"] == 1  # False＝1個だけの出品が無く、box にまとめ売り（ケースなど）が入っている。「1個で買う最安」とは書かない
        by_total: dict = {}
        for o in offers:
            if o["cups"] not in by_total or o["price"] < by_total[o["cups"]]["price"]:
                by_total[o["cups"]] = o
        small = by_total[min(by_total)]
        free = [o for o in singles if o["shipping"] == 2] or [o for o in offers if o["shipping"] == 2]
        hist = _history(con, cid, fid, today)
        vlabel, vcls = _verdict(hist, pu, cat["price_per"])  # 判定は unit のまま（丸めで判定が変わらないように）、表示だけ換算
        changed = changed_on([(h["date"], h["min_price"]) for h in hist])
        if cat["price_per"] != 1:
            hist = [{**h, "min_price": h["min_price"] * cat["price_per"]} for h in hist]
        # 商品の写真：JAN が一致した出品の画像から、1個売り → レビューが多い → 安い の順で選ぶ（まとめ売りの画像は箱が並ぶことが多い）
        pics = sorted([o for o in offers if o.get("image_url")],
                      key=lambda o: (o["boxes"] != 1, -(o.get("review_count") or 0), o["per_cup"]))
        img = pics[0]["image_url"] if pics else ""
        summary.append({"cat": cat, "fl": fl, "pk": pk, "best": best, "box": box, "bulk": bulk, "small": small, "n": len(offers),
                        "verdict": (vlabel, vcls), "img": img, "offers": offers, "changed": changed or today})

        packs = "、".join(dict.fromkeys(_pack_label(cat, fl, s) for s in fl["skus"]))

        def line(o):
            amt = f'<b>{yen(o["price"])}</b>（' if flat else f'<b>{_pc(o["per_unit"])}円/{pu}</b>（{_amt(o["cups"], u)}分 {yen(o["price"])}・'
            return f'{amt}{e(o["shop"])}）{(" " + _tori(o["name"])) if _tori(o["name"]) else ""} {ship(o)} {buy(o)}{sub100(fl, o)}'
        by_size = _size_lines(cat, fl, offers, box, pk)
        note = f'<b style="color:var(--ink)">{e(cat["answer_note"])}</b><br>' if cat.get("answer_note") else ""  # 互換品の「純正品ではありません」など、値段と一緒に見せる注意
        answer = (f'<div class="summary answer"><h2>今日の答え</h2><p class="muted small">{note}Yahoo!ショッピングの価格（{e(design.when([o["last_seen"] for o in offers]))}）</p><ul>'
                  + (f'<li><b>{"一番安い" if flat else f"1{pk}で買うなら、{pl}あたり一番安い"}</b>：{line(box)}</li>' if one else
                     f'<li><b>{pl}あたり一番安い（{box["boxes"]}{pk}のまとめ買い）</b>：{line(box)}</li><li>1{pk}だけの出品は、今日は見つかりません。</li>')
                  + (f'<li><b>まとめ買い（{bulk["boxes"]}{pk}）なら</b>：{line(bulk)}</li>' if bulk else "")
                  + "".join(f"<li><b>{e(t)}</b>：{line(o)}</li>" for t, o in by_size)
                  + (f'<li><b>一番少ない量で買うなら</b>：{_amt(small["cups"], u)}分 {yen(small["price"])}（{_pc(small["per_unit"])}円/{pu}・{e(small["shop"])}）{(" " + _tori(small["name"])) if _tori(small["name"]) else ""} {ship(small)} {buy(small)}{sub100(fl, small)}</li>'
                     if small is not box and all(small is not o for _, o in by_size) else "")
                  + (f'<li><b>送料無料の中で一番安い</b>：{line(free[0])}</li>' if free and free[0] not in (box, bulk) else "")
                  + (f'<li><b>{e(cat["month_label"])}</b>：約{box["per_cup"] / fl["months"]:,.0f}円/月'
                     f'（1{u}で約{_mlabel(fl)}使える目安で、1{pk}で買う最安 {_pc(box["per_cup"])}円/{u} を月数で割った値）</li>'
                     if one and fl.get("months") and cat.get("month_label") else "")
                  + f'<li><b>今日の価格</b>：<span class="badge {vcls}">{e(vlabel)}</span>{e(_floor_note(hist, pu))}</li></ul></div>')
        amz = _amazon_cta(conf, cat, fl, e)
        rows_total = "".join(
            f'<tr><td class="num"><b>{_amt(c, u)}分</b><div class="muted small">{o["boxes"]}{pk}</div></td><td class="num">{yen(o["price"])}</td>'
            f'<td class="num">{_pc(o["per_unit"])}円{sub100(fl, o)}</td><td>{shop_html(o["shop"])}{(" " + _tori(o["name"])) if _tori(o["name"]) else ""}<div>{ship(o)}</div><div class="allo-sp">{buy(o, "見る")}</div></td><td class="pc">{buy(o, "見る")}</td></tr>'  # 狭い画面だけ：「見る」を店名の下に
            for c, o in sorted(by_total.items()))
        old_new = "".join(_old_model_html(cat, cur, f, fid, "../") for f in cat["items"]
                          if f.get("old_model") and fid in (f["id"], f["old_model"]["id"]))
        by_amount = "" if _single(cat) else f"""<h2>買う量ごとの最安</h2>
<div class="tablewrap"><table class="list allo"><thead><tr><th>量</th><th>価格</th><th>{pl}あたり</th><th>ショップ</th><th class="pc"></th></tr></thead><tbody>{rows_total}</tbody></table></div>
"""
        rows_all = "".join(
            f'<tr><td class="rank r{min(i, 4)}">{i}</td><td class="thumb">{pic(o.get("image_url"), 40)}</td><td>{e(keep_tori(o["name"], 70))}<div class="muted small">{shop_html(o["shop"])}{(" " + _tori(o["name"])) if _tori(o["name"]) else ""}</div>'
            f'<div class="allo-sp small">{"" if flat else f'{_amt(o["cups"], u)}・'}{ship(o)} {buy(o, "見る")}</div></td>'  # 狭い画面だけ：個数・送料・リンクを名前の下に（右の列を隠して単価を最初の画面に）
            + (f'<td class="num"><b>{yen(o["price"])}</b></td>' if flat else
               f'<td class="num pc">{_amt(o["cups"], u)}</td><td class="num">{yen(o["price"])}</td><td class="num"><b>{_pc(o["per_unit"])}円</b></td>')
            + f'<td class="pc">{ship(o)}</td><td class="pc">{buy(o, "見る")}</td></tr>'
            for i, o in enumerate(offers[:25], 1))
        g_item = next(g for g in cat["groups"] if g["id"] == fl["group"])
        versus = ""  # 互換品のカタログだけ：純正品との差・注意・対応機種
        if cat.get("compatible"):
            if one and fid in genuine:
                gc, gf, go = genuine[fid]
                versus = (f'<div class="tablewrap"><table class="list"><thead><tr><th>1{pk}で買う最安</th><th>{pl}あたり</th><th>価格</th></tr></thead><tbody>'
                          f'<tr><td>この商品（互換品）</td><td class="num"><b>{_pc(box["per_unit"])}円</b></td><td class="num">{yen(box["price"])}</td></tr>'
                          f'<tr><td><a href="../../{gc["dir"]}/{gf["id"]}/index.html">純正品：{e(gf["name"])}</a></td><td class="num">{_pc(go["per_unit"])}円</td><td class="num">{yen(go["price"])}</td></tr>'
                          f'</tbody></table></div><p><b>{_diff_text(box["per_unit"], go["per_unit"])}</b>（{pl}あたり。送料・ポイントは含みません）</p>')
            versus = (f'<h2>純正品との単価の差</h2>{versus or "<p>1個で買う場合の価格が、この商品か純正品のどちらかで取れていないため、差を出していません。</p>"}'
                      f'<p class="small">保証や相談先の違いは<a href="../../guide/genuine-vs-compatible/index.html">純正品と互換品の違い</a>で説明しています。</p>'
                      + "".join(f"<p>※ {e(x)}</p>" for x in fl.get("cautions", []))
                      + (f'<h2>対応するプリンター</h2><p>{e("、".join(fl["fits"]))}</p><p class="muted small">出典：<a href="{e(fl["source"])}" target="_blank" rel="noopener">メーカー公式の製品ページ</a>（{e(fl["checked"])} 確認）</p>'
                         if fl.get("fits") else ""))
        notes = "\n".join(f'<p class="muted small">{n}</p>' for n in g_item.get("item_notes", tx["item_notes"]))  # 見出しごとに注記を変えられる
        # 「今日の答え」は h1 のすぐ下、説明文はその後（スマホの最初の画面に最安が入るように）。リコールとお酒の注意は、値段より先に目に入るよう枠の上に置く
        body = f"""<div class="caphead">{pic(img, 120, alt=fl["name"])}<h1>{tx["item_h1"].format(name=e(fl["name"]))}</h1></div>
{recallm.item_box([s["jan"] for s in fl["skus"]], "../../")}{alc_top}{answer}
<p>{_intro(tx["item_intro"], cat, fl, packs, pk)}</p>
{old_new}{amz}
{versus}
{by_amount}{f"<h2>{pl}あたりの最安値の推移</h2>{chr(10)}<figure class='diagram'>{_chart_pair(chart_svg, hist, 220)}</figure>{chr(10)}" if len(hist) >= 2 else ""}<h2>すべての出品（{"" if flat else f"{pl}あたりが"}安い順）</h2>
<div class="tablewrap"><table class="list allo"><thead><tr><th class="rank">順位</th><th class="thumb"></th><th>商品</th>{"<th>価格</th>" if flat else f'<th class="pc">{u}数</th><th>価格</th><th>{pl}あたり</th>'}<th class="pc">送料</th><th class="pc"></th></tr></thead><tbody>{rows_all}</tbody></table></div>
{_amazon_cta(conf, cat, fl, e, explain=False)}
{sib_html(fid)}
<p class="muted small">※ 価格はYahoo!ショッピングの公開情報から自動で取得したものです（取得時点：{e(_got(offers, updated))}。取り方は<a href="../../about/data/index.html">価格の取り方とデータの決まり</a>）。「送料別」の店舗は、送料を足すと順位が変わることがあります。送料・ポイント・クーポンは、販売ページでご確認ください。</p>
{notes}{alc_bottom}"""
        write(f"{d}/{fid}/index.html",
              page(conf, _item_title(cat, fl), body, 2,
                   _item_desc(cat, fl, box, pk, today, offers), updated,
                   [*group_trail(conf, cat), (cat["hub_name"], f"{d}/"), (fl["name"], f"{d}/{fid}/")],
                   noindex=len(offers) <= THIN_OFFERS, ld=_product_ld(cat, fl, offers, box, img, _item_desc(cat, fl, box, pk, today, offers))))

    # 一覧ページ
    sections = ""
    toc = []  # 見出しへ飛ぶボタン（id・見出し・件数）
    # 見出しごとの注記（g["note"]）が 2 つ以上の見出しで同じときは、表ごとにくり返さず、ページの最後の注記に 1 回だけ書く
    shown = [g for g in cat["groups"] if any(s["fl"]["group"] == g["id"] for s in summary)]
    notes_g = [g["note"] for g in shown if g.get("note")]
    shared_notes = [n for n in dict.fromkeys(notes_g) if notes_g.count(n) > 1]
    for g in cat["groups"]:
        xs = sorted([s for s in summary if s["fl"]["group"] == g["id"]], key=lambda s: s["box"]["per_cup"])
        if not xs:
            continue
        sid = f"s-{g['id']}"
        toc.append((sid, g["label"], len(xs), xs[0]["fl"]["name"]))
        pk = g.get("pack_word") or cat["pack_word"]
        monthly = bool(cat.get("month_label")) and any(s["fl"].get("months") for s in xs)

        def month_td(s):
            if not monthly:
                return ""
            m = s["fl"].get("months") if s["box"]["boxes"] == 1 else None
            return (f'<td class="num" data-l="1か月あたり（1{pk}で買う場合）">約{s["box"]["per_cup"] / m:,.0f}円<div class="muted small">1{u}で約{_mlabel(s["fl"])}</div></td>'
                    if m else f'<td class="num muted" data-l="1か月あたり（1{pk}で買う場合）">―</td>')

        def packs_short(fl):
            if all(s.get("loose") for s in fl["skus"]) and fl["skus"][0]["units"] == 1 and u in COUNT_UNITS:
                return f"{u}数は出品ごと"
            if all(s.get("loose") for s in fl["skus"]):
                return f"1{cw}{_qty(fl['skus'][0]['units'], u)}・本数は出品ごと"
            counts = list(dict.fromkeys(s["count"] for s in fl["skus"]))
            if cw in ("kg", "L"):  # 「0.6・0.9kg入り」「1.0・2.0kg入り」でなく「600g・900g入り」「1kg・2kg入り」
                return "・".join(_qty(c, cw) for c in counts) + "入り" + fl.get("note", "")
            return "・".join(str(c) for c in counts) + f"{cw}{'' if cat['unit'] == '台' else '入り'}" + fl.get("note", "")

        def price_tds(s):
            """「1個で買う最安」と「まとめ買いの最安」の 2 列。1個だけの出品が無い商品は、左を「―」にして、まとめ売りを右に出す"""
            box, bulk = (s["box"], s["bulk"]) if s["box"]["boxes"] == 1 else (None, s["box"])
            if flat:
                return f'<td class="num" data-l="1{pk}の最安"><b>{yen(s["box"]["price"])}</b></td>'
            return ((f'<td class="num" data-l="1{pk}で買う最安（{pl}あたり）"><b>{_pc(box["per_unit"])}円</b>{sub100(s["fl"], box)}<div class="muted small">{_amt(box["cups"], u)}分 {yen(box["price"])}</div></td>'
                     if box else f'<td class="num muted" data-l="1{pk}で買う最安（{pl}あたり）">―</td>')
                    + ("" if _single(cat) else f'<td class="num" data-l="まとめ買いの最安（{pl}あたり）">{_pc(bulk["per_unit"])}円{sub100(s["fl"], bulk)}<div class="muted small">{bulk["boxes"]}{pk} {yen(bulk["price"])}</div></td>'
                       if bulk else f'<td class="num muted" data-l="まとめ買いの最安（{pl}あたり）">―</td>'))
        rows = "".join(
            f'<tr><td class="rank r{min(i, 4)}">{i}</td><td class="thumb">{pic(s["img"], 48)}</td><td class="nm"><a href="{s["fl"]["id"]}/index.html">{e(s["fl"]["name"])}</a>'
            f'<div class="muted small">{e(packs_short(s["fl"]))}</div>{_amazon_mini(conf, cat, s["fl"], e)}</td>'
            + price_tds(s)
            + month_td(s)
            + ((f'<td class="num" data-l="純正品との差（1{pk}で買う最安どうし）">{_diff_text(s["box"]["per_unit"], genuine[s["fl"]["id"]][2]["per_unit"]).removeprefix("純正品より ")}</td>'
                if s["fl"]["id"] in genuine and s["box"]["boxes"] == 1 else f'<td class="num muted" data-l="純正品との差（1{pk}で買う最安どうし）">―</td>') if cat.get("compatible") else "")
            + ("" if _single(cat) else f'<td class="num" data-l="少量で買う最安">{yen(s["small"]["price"])}<div class="muted small">{_amt(s["small"]["cups"], u)}分</div></td>')
            + f'<td class="num" data-l="出品数">{s["n"]}</td></tr>'
            for i, s in enumerate(xs, 1))
        sections += (f'<section class="ser" id="{sid}"><h2>{e(g["label"])}</h2><div class="tablewrap"><table class="list hubt"><thead><tr><th class="rank">順位</th><th></th><th>商品</th>'
                     + (f"<th>1{pk}の最安</th>" if flat else f'<th>1{pk}で買う最安<br>（{pl}あたり）</th>') + ("" if _single(cat) else f'<th>まとめ買いの最安<br>（{pl}あたり）</th>')
                     + (f'<th>1か月あたり<br>（1{pk}で買う場合）</th>' if monthly else "")
                     + (f"<th>純正品との差<br>（1{pk}で買う最安どうし）</th>" if cat.get("compatible") else "")
                     + ("" if _single(cat) else "<th>少量で買う最安</th>") + '<th>出品数</th></tr></thead>'
                     f'<tbody>{rows}</tbody></table></div>'
                     + "".join(_old_model_html(cat, cur, f, "", "") for f in cat["items"] if f["group"] == g["id"])
                     + (f'<p class="muted small">{g["note"]}</p>' if g.get("note") and g["note"] not in shared_notes else "") + '</section>')
    points = "\n".join(f"<li>{p}</li>" for p in tx["hub_points"])
    fig = FIGURES[cat["hub_figure"]]() if cat.get("hub_figure") else ""
    fig += _calc_html(cat, summary, e)
    cp = cat.get("compat")
    if cp:
        build_compat(conf, cat, summary, updated, write)
    compat_link = (f'<p><b><a href="{cp["dir"]}/index.html">{e(cp["link_label"])} ›</a></b></p>' if cp else "")
    # 型番の入力欄（models.py）。型番ごとの行がある対応表のときだけ（「全モデル」などの説明だけの表には出さない）
    bodies = [x["body"] for x in compat_index(cat, summary)]
    finder = models.finder_html("../", updated, bodies[0], f'本体の型番で、使える{cp.get("kind", cat["hub_name"])}を探す') if bodies else ""
    # このカタログを含むブランド横断の比較ページ（config の cross_pages）へのリンク
    cross = [x for x in conf.get("cross_pages", []) if cat["id"] in x.get("catalogs", []) and not x.get("_off")]
    cross_link = (f'<p class="small">ほかのブランドと比べる：'
                  + "・".join(f'<a href="../{e(x["id"])}/index.html">{e(x["label"])} ›</a>' for x in cross)
                  + "</p>" if cross else "")
    trend = _trend_html(con, cat, today, chart_svg, e)
    # 先頭：きょうの最安（1 箱などで買う場合の単価の順）。型番で買う物が決まる消耗品では出さず、型番の入力欄を先頭にする
    top = ""
    mode = design.answer_mode(cat)
    xs = sorted(summary, key=lambda s: s["box"]["per_cup"])

    def amount(o):
        """65ml・580g のように書く（0.065L・0.58kg とは書かない）"""
        return _qty(o["cups"], u)

    def row(s):
        o = s["box"]
        x = "・".join(t for t in (_per100(cat, s["fl"], o), _recall_mark(s["fl"])) if t)
        return {"img": o.get("image_url") or s["img"], "name": s["fl"]["name"], "href": f'{s["fl"]["id"]}/index.html', "per": _pc(o["per_unit"]), "unit": pu,
                "total": (amount(o) if flat else f'{yen(o["price"])}（{amount(o)}分）') + (f"・{x}" if x else ""), "shop": o["shop"], "free": o["shipping"] == 2,
                "ship": SHIP.get(o["shipping"], SHIP[1])[0], "url": o["url"], "tori": bool(TORI_RE.search(o.get("name") or ""))}
    if mode in ("group", "item"):
        best: dict = {}
        for s in xs:
            best.setdefault(s["fl"][("group" if mode == "group" else "id")], s)
        ids = [x["id"] for x in (cat["groups"] if mode == "group" else cat["items"])]
        top = design.sizes([row(best[i]) for i in ids if i in best], pl,
                           design.when([best[i]["box"]["last_seen"] for i in ids if i in best]), *(("型番ごと", "の価格") if flat and mode == "item" else ()))
        top += _free_line(summary, [best[i]["box"] for i in ids if i in best], pu, (lambda o: "") if flat else (lambda o: f' {amount(o)}分 {yen(o["price"])}'), e)
    elif mode == "one" and xs:
        main, lines = row(xs[0]), []
        if xs[0]["box"]["boxes"] > 1:
            main["label"] = f'きょうの最安（{xs[0]["box"]["boxes"]}{xs[0]["pk"]}のまとめ買い）'
        many = min([s["bulk"] for s in summary if s["bulk"]], key=lambda o: o["per_cup"], default=None)
        if many and many["per_cup"] < xs[0]["box"]["per_cup"] and _pc(many["per_unit"]) != main["per"]:
            ms = next(s for s in summary if s["bulk"] is many)
            main.setdefault("label", f'きょうの最安（1{xs[0]["pk"]}で買う場合）')  # 単位は最安の商品（1つで買う側）の数え方。まとめ買いの商品のではない
            lines.append(f'まとめ買いなら <b>{_pc(many["per_unit"])}円/{pu}</b>（<a href="{ms["fl"]["id"]}/index.html">{e(ms["fl"]["name"])}</a> {amount(many)}分 {yen(many["price"])}）')
        if not main["free"]:
            fr = min([(o["per_cup"], o["price"], s["fl"]["name"], s["fl"]["id"], o) for s in summary for o in s["offers"] if o["shipping"] == 2 and o["boxes"] == 1],
                     key=lambda x: x[:2], default=None)
            if fr:
                lines.append(f'送料無料で一番安いのは <b>{_pc(fr[4]["per_unit"])}円/{pu}</b>（<a href="{fr[3]}/index.html">{e(fr[2])}</a> {amount(fr[4])}分 {yen(fr[1])}）')
        main["lines"] = lines
        hs = _history(con, cid, xs[0]["fl"]["id"], today)
        top = design.answer(main, [row(s) for s in xs[1:3]],
                            design.spark([(h["date"], h["min_price"]) for h in hs], f'この商品の{pl}あたりの最安{"（まとめ買いを含む）" if xs[0]["bulk"] else ""}'),
                            design.when([xs[0]["box"]["last_seen"]]))
    elif xs:  # 型番で買う物が決まる消耗品など：大きなカードは出さず、最安を 1 行だけ（型番で確かめる注意を添える）
        o = xs[0]["box"]
        top = design.cheapest_line(
            row(xs[0]), f'きょうの{pl}あたりの最安' + (f'（{o["boxes"]}{xs[0]["pk"]}のまとめ買い）' if o["boxes"] > 1 else f'（1{xs[0]["pk"]}で買う場合）'),
            design.when([o["last_seen"]]),
            "使える物は本体の型番で決まります。下の入力欄か表で、使える物を確かめてから選んでください。" if cat.get("compat") or cat.get("compatible") else "")
    # 説明文は比べる表の下に置くので、たたまずに見せる（読む人は表を見たあとに読む）
    intro = f'<p>{_spec_table(tx["hub_intro"])}</p>'
    # 「購入・使用していません」はフッターにも同じことが書いてあるので、一覧ページの注記からは外す
    hub_note = re.sub(r"当サイトは、?商品を実際に購入・使用していません。", "", tx["hub_note"].format(updated=e(_got([o for s in summary for o in s["offers"]], updated)))).strip()
    # 見出しの下に、比べている商品数・出品数と送料の扱い（表に出している商品の出品だけを数える）
    shown_ids = {g["id"] for g in shown}
    listed = [s for s in summary if s["fl"]["group"] in shown_ids]
    meta = design.hub_meta(len(listed), [o["shipping"] for s in listed for o in s["offers"]], pl)
    # 表の見方（列の意味と「―」）。数え方（袋・箱など）が見出しごとに違うときは、最初の見出しのものに「など」を付ける
    pks = list(dict.fromkeys(g.get("pack_word") or cat["pack_word"] for g in shown))
    legend = (f'<p class="muted small">表の見方：「1{pks[0] if pks else ""}で買う最安」{"など" if len(pks) > 1 else ""}は1つだけで売っている出品、'
              f'「まとめ買いの最安」は2つ以上のまとめ売りの中の最安です。まとめ買いは、1つで買うより{e(pl)}あたりで安いときか、1つだけの出品が無いときに出します。'
              f'「少量で買う最安」は、いちばん少ない量の出品の最安（総額）です。「―」は当てはまる出品が無いものです。</p>' if sections and not _single(cat) else "")
    # 比べる表（きょうの最安・型番の入力欄・表）を説明文より先に置く。選び方ガイドへのリンク（LEAD）は表より上に残す
    hub = f"""{design.tag(design.genre(cat), "../")}<h1>{tx["hub_h1"]}</h1>
{meta}{recallm.list_box([(s["fl"]["name"], f'{s["fl"]["id"]}/index.html', [k.get("jan", "") for k in s["fl"]["skus"]]) for s in listed], "../")}{alc_top}{top}{finder}{design.LEAD}
{_finder_html(toc, 'id="calc"' in fig, bool(trend), e)}
{_amazon_hub(conf, cat, e)}
{legend}{sections}
{intro}{compat_link}{cross_link}
<div class="summary"><b>30秒でわかるポイント</b><ul>
{points}</ul></div>
{fig}
{trend}
{_amazon_hub(conf, cat, e, explain=False)}
{_related(conf, cat, e, con, today)}
<p class="muted small">{hub_note} <a href="../about/data/index.html">価格の取り方とデータの決まり</a></p>
{"".join(f'<p class="muted small">{n}</p>' for n in shared_notes if n.removeprefix("※").strip() not in hub_note)}
{alc_bottom}{FINDER_JS if sum(t[2] for t in toc) >= FINDER_MIN else ""}"""
    # 表の各マスの狭い画面用の見出し（data-l）は見出しの組ごとの class にしてページ内の <style> に 1 回だけ書く（/ocha/・/churu/ を軽くする。/ranking/ と同じ）
    write(f"{d}/index.html", page(conf, tx["hub_title"], _hoist_labels(hub), 1, tx["hub_desc"], updated,
                                  [*group_trail(conf, cat), (cat["hub_name"], f"{d}/")], ld=_hub_item_list(conf, cat, summary)))
    return summary


def build_compat(conf, cat: dict, summary: list[dict], updated: str, write) -> None:
    """本体の品番 → 使える交換品（カタログの compat）の対応表ページ。各交換品には今日の1単位あたり最安を添える"""
    from . import models
    from .site import e, group_trail, page
    cp, d, u = cat["compat"], cat["dir"], cat["unit"]
    fmap = {f["id"]: f for f in cat["items"]}
    best = {s["fl"]["id"]: s for s in summary}

    def cell(fid, first):
        fl = fmap[fid]
        s = best.get(fid)
        price = (f'<div class="muted small">1{e(s["pk"])}で買う最安 {_pc(s["box"]["per_unit"])}円/{cat["price_unit"]}'
                 + (f'・約{s["box"]["per_cup"] / fl["months"]:,.0f}円/月' if fl.get("months") and cat.get("month_label") else "")
                 + '</div>') if s else '<div class="muted small">今日の出品なし</div>'
        name = f'<a href="../{fid}/index.html">{e(fl["name"])}</a>' if s else e(fl["name"])
        tag = f' <span class="badge">{e(cp["first_label"])}</span>' if fid == first else ""
        return f'<li>{name}{tag}{price}</li>'

    def bodies_html(r):
        # series_text：型番ではなく「全モデル」などの説明（アンカーを付けず、横断の /taiou/ にも載せない）
        if r.get("series_text"):
            return "・".join(e(b) for b in r["bodies"])
        # 家電のカタログで値段の取れた消耗品がある行は、型番ごとのページへリンクする（models.has_page と同じ条件）
        linked = cat["group"] == models.GROUP and any(f in best for f in r["items"])
        return "・".join(f'<span id="{body_anchor(b)}">'
                        + (f'<a href="../../{models.model_path(b)}">{e(b)}</a>' if linked else e(b)) + '</span>' for b in r["bodies"])

    sections = ""
    for sec in cp["sections"]:
        rows = "".join(
            f'<tr><td><b>{bodies_html(r)}</b>' + (f'<div class="muted small">{e(r["status"])}</div>' if r.get("status") else "")
            + f'</td><td><ul class="plain">{"".join(cell(f, r.get("first")) for f in r["items"])}</ul>'
            + (f'<div class="muted small">{e(r["note"])}</div>' if r.get("note") else "") + source_html(r) + '</td></tr>'
            for r in sec["rows"])
        sections += (f'<h2>{e(sec["label"])}</h2>' + (f'<p class="muted small">{e(sec["note"])}</p>' if sec.get("note") else "")
                     + f'<div class="tablewrap"><table class="list compat"><thead><tr><th>{e(cp.get("body_th", "本体の品番"))}</th><th>{e(cp.get("item_th", "使える純正の交換品"))}</th></tr></thead>'
                     f'<tbody>{rows}</tbody></table></div>')
    notes = "\n".join(f'<p class="muted small">{n}</p>' for n in cp["notes"])
    body = f"""<h1>{e(cp["h1"])}</h1>
<p>{cp["intro"]}</p>
{sections}
<p><a href="../index.html">{e(cat["hub_name"])}の最安値比較（一覧）へ ›</a></p>
<p><a href="../../taiou/index.html">ほかの消耗品も、本体の型番から探す ›</a></p>
<p class="muted small">※ 価格はYahoo!ショッピングの公開情報から自動で取得しています（取得時点：{e(_got([o for s in summary for o in s["offers"]], updated))}。取り方は<a href="../../about/data/index.html">価格の取り方とデータの決まり</a>）。</p>
{notes}"""
    write(f"{d}/{cp['dir']}/index.html",
          page(conf, cp["title"], body, 2, cp["desc"], updated,
               [*group_trail(conf, cat), (cat["hub_name"], f"{d}/"), (cp["crumb"], f"{d}/{cp['dir']}/")], ld=_compat_item_list(conf, cat, summary)))


def source_html(row: dict) -> str:
    """対応表の行の出典（source：メーカー公式ページの URL。複数なら配列）と確認日（checked）。どちらも無ければ空"""
    from .site import e
    src = row.get("source") or []
    urls = [u for u in ([src] if isinstance(src, str) else src) if re.match(r"https?://", u)]
    parts = []
    if urls:
        parts.append("出典（メーカー公式）：" + "・".join(
            f'<a href="{e(u)}" target="_blank" rel="noopener">{e(re.sub(r"^https?://(?:www[.])?", "", u).split("/")[0])}{f"（{i}）" if len(urls) > 1 else ""}</a>'
            for i, u in enumerate(urls, 1)))
    if row.get("checked"):
        parts.append(f'{e(row["checked"])} 確認')
    return f'<div class="muted small">{"　".join(parts)}</div>' if parts else ""


def body_anchor(body: str) -> str:
    """対応表ページで本体の型番に付けるアンカー（/<カタログ>/<compat.dir>/#m-MD301 など）"""
    return "m-" + re.sub(r"[^A-Za-z0-9]+", "-", body).strip("-")


def compat_index(cat: dict, summary: list[dict]) -> list[dict]:
    """カタログの compat を本体の型番ごとに展開する（全カタログ横断の「本体の型番で探す」ページ用）

    返す要素：body（型番）・status・series（compat の見出し）・cat・kind（消耗品の種類）・items（[(交換品, 今日のまとめ or None)]）・first・row（compat の行そのもの）
    """
    cp = cat.get("compat")
    if not cp:
        return []
    fmap = {f["id"]: f for f in cat["items"]}
    best = {s["fl"]["id"]: s for s in summary}
    out = []
    for sec in cp["sections"]:
        for r in sec["rows"]:
            if r.get("series_text"):
                continue
            for b in r["bodies"]:
                out.append({"body": b, "status": r.get("status", ""), "series": sec["label"], "cat": cat,
                            "kind": cp.get("kind", cat["hub_name"]), "first": r.get("first"), "row": r, "items": [(fmap[f], best.get(f)) for f in r["items"]]})
    return out
