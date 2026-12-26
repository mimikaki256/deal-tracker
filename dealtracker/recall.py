"""リコール情報のページ（/recall/、BACKLOG 0recall）。data/recalls.json（scripts/recall_fetch.py が作る）から作る。

- /recall/：区分へのリンクと新着（対応開始日の新しい順）
- /recall/<区分>/：区分ごとの一覧（新しい順、PER_PAGE 件ずつ。2 ページ目からは /recall/<区分>/2/）
- /recall/battery/：モバイルバッテリーのリコール（題名・商品名・対象の特定情報に「モバイルバッテリー」があるもの。1 件も無ければ作らない）
- /recall/<区分>/r<管理番号>/：1 件のページ。全件に作る（ユーザーの決定 2026-12-20。detail_pages を参照）

書き方の決まり：公式の案内に書いてあること以外は書かない。「対象外」「安全」「おすすめ」「人気」とは書かない。
連絡先の電話番号・メールアドレスは出さない（scrub_contacts で省く）。
出典（消費者庁リコール情報サイト）と、プライスログが加工したことを全ページに書く（公共データ利用規約 第1.0版）。
"""
from __future__ import annotations

import json
import re
import unicodedata
from urllib.parse import quote

from .common import DATA_DIR, close_cut, open_brackets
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
BATTERY_FEATURE_URL = "https://www.recall.caa.go.jp/result/detail.php?rcl=00000034421&screenkbn=01"  # 消費者庁の特集「モバイルバッテリー」
# 消費者庁リコール情報サイトの題名では、モバイルバッテリーの多くが「リチウム電池内蔵充電器：…」と書かれている
_BATTERY_WORDS = re.compile(r"モバイル[・･]?バッテリー|USBモバイル電源|リチウム(?:イオン)?電池内蔵充電器|power ?bank|パワーバンク", re.I)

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


# 題名などの言い方では拾えないが、詳細ページでモバイルバッテリー（携帯機器に外から給電する電池）と確かめたもの。
# 27615・27142 は消費者庁の特集「モバイルバッテリー」（00000034421）に載っているもの。同じ特集のソニー NP-F750/F550
# （00000008211）はビデオカメラ用の電池なので入れない
_BATTERY_RCL = {
    "00000027615",  # ベルキン ポータブルワイヤレス充電スタンド（リチウムイオンバッテリー内蔵）WIZ003
    "00000027142",  # あさひ 充電式バッテリー【moon】リチウム蓄電池 LX-BAT（電気用品安全法の表示の不備）
    "00000002399",  # プリモ パワーコア マルチアダプター充電器（Primo Power Core Battery Pack）
    "00000002482",  # Juice Pack Air for iPod touch 4G（バッテリー内蔵ケース。題名は「バッテリー（携帯電話機用）」）
}


def is_battery(r: dict) -> bool:
    return r.get("rcl") in _BATTERY_RCL or any(_BATTERY_WORDS.search(str(r.get(k, ""))) for k in ("title", "product", "target_info"))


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


# 対象の特定情報の行のうち、お手元の品が対象かを確かめるのに使う項目（見出し → 行の名前）。書いてあるものだけ出す
_FACT_KEYS = (
    ("期間", ("販売期間", "販売日", "製造期間", "製造日", "出荷時期", "出荷日", "製作期間", "製作期間の全体の範囲")),
    ("期限", ("賞味期限", "消費期限")),
    ("ロット・製造番号", ("対象ロット", "ロット番号", "ロット", "製造番号")),
    ("事業者", ("リコール事業者名", "製造販売業者の名称")),
)
_FACT_LINE = re.compile(r"^\s*[（(]?([^：:\n（）()]{1,12}?)[）)]?[\s\u3000]*[：:）)][\s\u3000]*(.*)$")


_CORP = re.compile(r"株式会社|有限会社|合同会社|合資会社|合名会社|(?:一般|公益)?(?:社団|財団)法人|協同組合|Co\.,? ?Ltd|Inc\.|LLC|GmbH|Limited", re.I)


def _company_line(x: str) -> bool:
    """続きの行が、別の 1 社の名前か（「デンヨー株式会社」は別の会社、「（現エレコム株式会社）」は前の会社の言い添え）"""
    return bool(_CORP.search(x)) and not re.match(r"[（(【\[]", x)


def facts(r: dict) -> list[tuple[str, str]]:
    """対象の特定情報から、期間・期限・ロット・事業者の行を取り出す（[(見出し, 本文)]。本文は公式の書き方のまま、法人番号は省く。
    次の行が「項目：」で始まらず空行でもなければ続きとして足す。長いものは 160 字で切る（全部は詳細に）"""
    lines = str(r.get("target_info") or "").splitlines()
    got: dict = {}
    for i, l in enumerate(lines):
        m = _FACT_LINE.match(l)
        if not m:
            continue
        key = re.sub(r"[\s\u3000]", "", m.group(1))
        key = "製作期間（全体の範囲）" if key == "製作期間の全体の範囲" else key
        head = next((h for h, ks in _FACT_KEYS if key.replace("（全体の範囲）", "の全体の範囲") in ks), None)
        if not head or head in got:
            continue
        v = [m.group(2).strip()]
        for nx in lines[i + 1:]:
            if not nx.strip() or _FACT_LINE.match(nx):
                break
            v.append(nx.strip())
        v = [re.sub(r"[（(]法人番号[^）)]*[）)]", "", x).strip(" \u3000\xa0") for x in v]
        t = v[0]
        for x in v[1:]:
            if x:   # 事業者が 1 行に 1 社ずつ並んでいるもの（行の頭が括弧でない会社名）は、行を分けたまま出す。それ以外は続きの文としてつなぐ
                t += ("\n" if head == "事業者" and t and _company_line(x) else " ") + x
        t = t.strip(" \u3000\xa0")
        if t:
            got[head] = (key, t if len(t) <= 160 else close_cut(t[:158], 162) + "…（全部は下の詳細に）")
    return [(f"{k}" if h in ("期間", "期限", "事業者") else h, t) for h, (k, t) in ((h, got[h]) for h, _ in _FACT_KEYS if h in got)]


def source_line(updated: str) -> str:
    return (f'<p class="muted small">出典：消費者庁リコール情報サイト（<a href="{SOURCE_URL}" target="_blank" rel="noopener">{SOURCE_URL}</a>）'
            f'の情報（商品の写真を含む）をもとにプライスログが加工して作成。取得日 {e(updated)}。</p>')


IMG_DIR = DATA_DIR / "recall_img"   # scripts/recall_images.py が置く写真（1 件 1 枚・長い辺 240px）


def img_tag(r: dict, rel: str, size: int, float_right: bool = True) -> str:
    """リコールの商品の写真（消費者庁リコール情報サイトの 1 枚目を縮めたもの）。無ければ空。
    一覧では右に小さく、1 件のページでは見出しの横に出す"""
    if not (IMG_DIR / f'{r["rcl"]}.jpg').exists():
        return ""
    style = "object-fit:contain;background:#fff;border:1px solid var(--line);border-radius:8px" + (";float:right;margin:0 0 8px 12px" if float_right else "")
    return (f'<img src="{rel}{TOP}/img/{e(r["rcl"])}.jpg" alt="{e(_main_title(r)[:60])}の写真" width="{size}" height="{size}"'
            f'{" loading=\"lazy\"" if float_right else ""} style="{style}">')


def row(r: dict, cat_link: str = "", detail: str = "", rel: str | None = None) -> str:
    """1 件の枠（値下がり履歴と同じ .deal の枠）。cat_link は区分のページへのリンク（/recall/ の新着など、区分が混ざる一覧で出す）。
    detail は 1 件のページへの相対リンク（あるときだけ）"""
    title, product = _main_title(r), str(r.get("product", "")).strip()
    lines = [f'<b>{e(title)}</b>']
    if product and product not in title:
        lines.append(f"商品名：{e(product)}")
    if r.get("action"):
        lines.append(f"対応方法：{e(r['action'])}")
    if r.get("reason"):
        lines.append(f"理由：{e(r['reason'])}")
    if r.get("models"):
        lines.append(f'<span class="small">型番など：{_few(r["models"], 6)}</span>')
    if r.get("jan"):
        lines.append(f'<span class="small">JAN：{_few(r["jan"], 8)}</span>')
    if r.get("sale_periods"):
        lines.append(f'<span class="small">販売期間など：{_few(r["sale_periods"], 3)}</span>')
    lines.append(f'<a href="{e(r["url"])}" target="_blank" rel="noopener">公式の案内（消費者庁リコール情報サイト）›</a>')
    if detail:
        lines.append(f'<a href="{detail}">このリコールのページ ›</a>')
    more = _more(r)
    more = f'<details><summary class="small" style="padding:7px 0">対象の特定情報・対応方法の詳細</summary>{more}</details>' if more else ""
    meta = f'対応開始日 {e(r.get("start_date", ""))}' + (f' ・ {cat_link}' if cat_link else "")
    thumb = img_tag(r, rel, 72) if rel is not None else ""
    return f'<div class="deal" id="r{e(r["rcl"])}">{thumb}<span class="muted small">{meta}</span><br>' + "<br>".join(lines) + more + '<div style="clear:both"></div></div>'


def _more(r: dict) -> str:
    """対象の特定情報・対応方法の詳細・参照情報（連絡先は省く）"""
    more = ""
    if r.get("target_info"):
        more += f'<p><b class="small">対象の特定情報</b><br><span class="small">{_text(r["target_info"])}</span></p>'
    if r.get("action_detail"):
        more += f'<p><b class="small">対応方法の詳細</b><br><span class="small">{_text(r["action_detail"])}</span></p>'
    refs = [u for u in r.get("references", []) if re.match(r"https?://", str(u))]
    if refs:
        more += ('<p><b class="small">参照情報</b><br>' + "<br>".join(
            f'<a class="small" href="{e(u)}" target="_blank" rel="noopener">{e(u)}</a>' for u in refs) + '</p>')
    return more


# /recall/ の「キーワードで探す」：よく探される種類の候補（件数が CHIP_MIN 以上のものだけ、多い順に出す）
CHIP_WORDS = ("モバイルバッテリー", "ポータブル電源", "充電器", "製氷機", "タップ", "ヒーター", "ストーブ", "加湿器", "扇風機",
              "ドライヤー", "炊飯器", "照明", "自転車", "乗用車", "バイク", "タイヤ", "チャイルドシート", "ベビーカー", "おもちゃ",
              "アレルゲン", "異物", "カビ", "細菌", "化粧品", "シャンプー", "医薬品")
CHIP_MIN, CHIP_MAX, CHIP_TOP = 2, 12, 4


def _key(s: str) -> str:
    """検索の比べ方（サイト内検索の k() と同じ：全角半角をそろえ、大文字・ひらがなにし、空白・記号を外す）"""
    s = unicodedata.normalize("NFKC", str(s or "")).upper()
    s = "".join(chr(ord(c) - 96) if "ァ" <= c <= "ヶ" else c for c in s)
    return re.sub(r"[\s\-‐－ー～〜~・()（）「」]", "", s)


def _find_text(r: dict) -> str:
    """1 件のリコールで探す対象の文字（題名〔メーカー名を含む〕・商品名・理由・型番・JAN）。
    対象の特定情報は入れない（食品はほぼ全件に「賞味期限」があり、種類の件数が当てにならなくなる）"""
    words = [_main_title(r), str(r.get("product", "")), str(r.get("reason", ""))[:200]] \
        + [str(x) for x in r.get("models", [])[:20]] + [str(x) for x in r.get("model_codes", [])[:20]] + [str(x) for x in r.get("jan", [])[:20]]
    return " ".join(dict.fromkeys(w for w in words if w.strip()))[:800]


def search_data(rs: list[dict], made: set, paths: dict, label: dict) -> list[dict]:
    """recall/data.json の行：t 題名、u サイトの根からのパス、s 区分・日付・対応、x 探す対象"""
    return [{"t": _main_title(r)[:80], "u": (detail_path(r) if r["rcl"] in made else paths[r["rcl"]]),
             "s": f'{label[slug_of(r)]}・{r.get("start_date", "")}・{r.get("action", "")}'[:80], "x": _find_text(r)} for r in rs]


def chips(rs: list[dict]) -> list[tuple[str, int]]:
    keys = [_key(_main_title(r) + " " + _find_text(r)) for r in rs]
    n = [(w, sum(1 for k in keys if _key(w) in k)) for w in CHIP_WORDS]
    return sorted([x for x in n if x[1] >= CHIP_MIN], key=lambda x: -x[1])[:CHIP_MAX]


def search_box(rel: str, cs: list[tuple[str, int]], prefix: str = "", what: str = "リコール", n_bat: int = 0) -> str:
    """キーワードで探す枠。data.json は入力したときに読む。prefix があればその区分のページだけ探す。
    JavaScript が無いときは、種類のリンクがサイト内検索に飛ぶ。モバイルバッテリーは専用のページ（n_bat 件）へのリンクにする
    （専用のページは「リチウム電池内蔵充電器」なども含めて集めているので、語で探すより多い）"""
    if n_bat:
        cs = sorted([(w, n_bat if w == BATTERY[1] else n) for w, n in cs if w != BATTERY[1]] + [(BATTERY[1], n_bat)], key=lambda x: -x[1])
    a = [f'<a href="{rel}{TOP}/{BATTERY[0]}/index.html">{e(w)}（{n}）</a>' if w == BATTERY[1] and n_bat else
         f'<a href="{rel}search/index.html?q={quote(w)}" data-q="{e(w)}">{e(w)}（{n}）</a>' for w, n in cs]
    # 375px では 12 個並べると約 360px を取り新着が下がるので、件数の多い CHIP_TOP 個だけ出し、残りは開閉の中に入れる（リンクは全部残す）
    chip = (f'<nav class="subtoc" aria-label="よく探される種類">{"".join(a[:CHIP_TOP])}</nav>'
            + (f'<details class="small"><summary>ほかの種類（あと {len(a) - CHIP_TOP}）</summary><nav class="subtoc" aria-label="よく探されるほかの種類">{"".join(a[CHIP_TOP:])}</nav></details>'
               if len(a) > CHIP_TOP else "")) if a else ""
    return (f'<h2 id="find">{e(what)}を探す</h2>'
            f'<form id="rsf" class="sbox hs" role="search" hidden><input id="rsq" type="search" placeholder="メーカー名・商品名・型番・JAN（例：モバイルバッテリー）" autocomplete="off" aria-label="リコールを探す語"><button type="submit">探す</button></form>'
            + '<p id="rsn" class="muted small" aria-live="polite"></p><ul id="rsr" class="guidelist"></ul>'
            + (f'<p class="small muted">よく探される種類（件数）</p>{chip}' if chip else "")
            + '<script>(function(){var f=document.getElementById("rsf"),q=document.getElementById("rsq"),n=document.getElementById("rsn"),r=document.getElementById("rsr"),D=null,L=0;f.hidden=false;'
            + 'function k(s){s=(s||"");s=s.normalize?s.normalize("NFKC"):s;s=s.toUpperCase().replace(/[\\u30a1-\\u30f6]/g,function(c){return String.fromCharCode(c.charCodeAt(0)-96)});return s.replace(/[\\s\\-‐－ー～〜~・()（）「」]/g,"")}'
            + 'function h(s){return String(s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",\'"\':"&quot;"}[c]})}'
            + f'var P="{e(prefix)}",R="{rel}";'
            + 'function load(){if(L)return;L=1;fetch(R+"recall/data.json").then(function(x){return x.json()}).then(function(a){D=a.filter(function(d){return !P||d.u.indexOf(P)==0});D.forEach(function(d){d.T=k(d.t);d.K=k(d.t+" "+d.s+" "+d.x)});go()}).catch(function(){n.textContent="データを読み込めませんでした。時間をおいてお試しください。"})}'
            + 'function go(){var v=q.value.trim();r.innerHTML="";if(!v){n.textContent="";return}if(!D){n.textContent="読み込み中…";load();return}'
            + 'var ws=v.split(/[\\s　]+/).map(k).filter(Boolean),hit=D.filter(function(d){return ws.every(function(w){return d.K.indexOf(w)>=0})});'
            + 'hit.sort(function(a,b){return(ws.every(function(w){return a.T.indexOf(w)>=0})?0:1)-(ws.every(function(w){return b.T.indexOf(w)>=0})?0:1)});'
            + 'n.textContent=hit.length?"「"+v+"」のリコール "+hit.length+"件"+(hit.length>50?"（新しい順に50件を表示）":""):"「"+v+"」に当てはまるリコールは見つかりませんでした（載せているのは消費者庁リコール情報サイトに載ったものだけです）。型番の一部やメーカー名でもお試しください。";'
            + 'r.innerHTML=hit.slice(0,50).map(function(d){return\'<li><a href="\'+R+h(d.u)+\'"><b>\'+h(d.t)+\'</b></a><br><span class="muted small">\'+h(d.s)+\'</span></li>\'}).join("")}'
            + 'q.addEventListener("input",go);q.addEventListener("focus",load);f.addEventListener("submit",function(ev){ev.preventDefault();go()});'
            + 'Array.prototype.forEach.call(document.querySelectorAll("a[data-q]"),function(a){a.addEventListener("click",function(ev){ev.preventDefault();q.value=a.getAttribute("data-q");go();q.scrollIntoView({block:"center"})})});})();</script>')


def _anchor_paths(groups: dict) -> dict:
    """管理番号 → その行がある区分のページのパス（ルートから、#r… つき）"""
    out = {}
    for sl, rs in groups.items():
        for i, r in enumerate(rs):
            p = i // PER_PAGE + 1
            out.setdefault(r["rcl"], f'{TOP}/{sl}/' + (f"{p}/" if p > 1 else "") + f'#r{r["rcl"]}')
    return out


CATALOG_DIR = DATA_DIR.parent / "catalogs"
DETAIL_ALL = True    # 全件の 1 件のページを作る（ユーザーの決定 2026-12-20）。False で JAN が一致したものだけ
SIBS = 6             # 1 件のページに出す「同じ種類のほかの商品」の数
OTHERS = 5           # 1 件のページに出す「同じ区分の新しいリコール」の数（近いリコールは kin_of が別に出す）


def catalog_items(root=CATALOG_DIR) -> dict:
    """カタログの JAN → {"dir", "fid", "name", "sibs": [(fid, name), …]}（有効なカタログだけ）。読めないカタログは飛ばす"""
    out = {}
    for f in sorted(root.glob("*.json")):
        try:
            with open(f, encoding="utf-8-sig") as fh:
                cat = json.load(fh)
            if cat.get("enabled") is False or not cat.get("dir"):
                continue
            fls = [(str(fl["id"]), str(fl.get("name", fl["id"])), [str(s.get("jan", "")) for s in fl.get("skus", [])]) for fl in cat.get("items", [])]
        except Exception:
            continue
        for fid, name, jans in fls:
            for j in jans:
                if re.fullmatch(r"\d{8}|\d{13}", j):
                    out.setdefault(j, {"dir": str(cat["dir"]), "fid": fid, "name": name,
                                       "sibs": [(x, n) for x, n, _ in fls if x != fid]})
    return out


def _by_year(chunk: list[dict], detail, rel: str | None = None) -> str:
    """区分のページの行を対応開始年の見出しで区切る（新しい順のまま）。年が 2 つ以上あれば、頭に年への飛び先を出す。
    件数はこのページに載っている分。"""
    years: dict = {}
    for r in chunk:
        years.setdefault(str(r.get("start_date", ""))[:4] or "不明", []).append(r)
    if len(years) < 2:
        return "".join(row(r, detail=detail(r), rel=rel) for r in chunk)
    nav = ('<nav class="subtoc" aria-label="対応開始年">' + "".join(
        f'<a href="#y{y}">{e(y)}{"" if y == "不明" else "年"}</a>' for y in years) + '</nav>')
    return nav + "".join(
        f'<h2 id="y{y}">{e(y)}{"" if y == "不明" else "年"}<span class="muted small">（{len(xs)}件）</span></h2>'
        + "".join(row(r, detail=detail(r), rel=rel) for r in xs) for y, xs in years.items())


def detail_path(r: dict) -> str:
    return f'{TOP}/{slug_of(r)}/r{r["rcl"]}/'


# ---- 置き換えの商品（BACKLOG 0recall。まずモバイルバッテリー）
REPL = 3              # 1 件のページに出す「置き換えの商品」の数
_MAH = re.compile(r"(?<![\d.])(\d{1,2}[,，]?\d{3})\s*mAh", re.I)
# 出力（W）。型番の中の W（W-07・3WAY・10440W など）を拾わないように、前が英数字・ハイフンでなく、後ろが英数字でないものだけ。5〜200W
_WATT = re.compile(r"(?<![A-Za-z0-9\-.])(\d{1,3}(?:\.\d)?)\s*W(?![A-Za-z0-9])")
_WIRELESS = re.compile(r"ワイヤレス|MagSafe|マグセーフ|MagGo|Qi", re.I)
_NOT_BATTERY = re.compile(r"カイロ|ヒーター|ベスト|扇風機|ファン|ライト|バッテリー付")   # モバイルバッテリーの種類に入っている、ほかの機器（容量が同じでも置き換えにならない）
_GENERIC = re.compile(r"モバイル[・･]?バッテリー|リチウム(?:イオン)?電池内蔵充電器|リチウム(?:イオン)?電池|充電器|パワーバンク|POWERBANK|大容量|ワイヤレス|急速|ポータブル電源|ポータブル|蓄電池|バッテリー|携帯|用|の")


def _norm(s: str) -> str:
    import unicodedata
    return re.sub(r"[\s\-‐‑–—―−_.・･/（）()「」【】\[\]、,，]", "", unicodedata.normalize("NFKC", str(s or "")).upper())


def battery_spec(r: dict) -> dict | None:
    """リコールの題名・商品名・対象の特定情報から読める容量（mAh）と出力（W）。容量が読めなければ None（置き換えの商品を出さない）。
    型番ごとに容量が違うときは大きいほう（どの型番のかわりにもなるように）"""
    t = " ".join(str(r.get(k) or "") for k in ("title", "product", "target_info")) + " " + " ".join(str(x) for x in r.get("models") or [])
    mah = [int(re.sub(r"[,，]", "", m)) for m in _MAH.findall(t)]
    mah = [m for m in mah if 1000 <= m <= 50000]
    if not mah:
        return None
    w = [float(x) for x in _WATT.findall(t)]
    w = [x for x in w if 5 <= x <= 200]
    head = " ".join(str(r.get(k) or "") for k in ("title", "product"))
    return {"mah": max(mah), "w": max(w) if w else None, "wireless": bool(_WIRELESS.search(head))}


def _recall_marks(rs: list[dict]) -> tuple[set, set]:
    """モバイルバッテリーのリコールの型番（英字と数字を含む 4 字以上）と商品名（一般的な語を除いて 6 字以上・英字を含む）。
    これに当たる出品は置き換えの商品に出さない（型番違い・シリアル番号で対象が決まるものも、広めに外す）"""
    codes, names = set(), set()
    for r in rs:
        t = " ".join(str(r.get(k) or "") for k in ("title", "product", "target_info"))
        for x in list(r.get("models") or []) + list(r.get("model_codes") or []) + re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]{3,}", t):
            u = _norm(re.sub(r"[(（].*", "", str(x)))
            if (len(u) >= 4 and re.search(r"[A-Z]", u) and re.search(r"\d", u)
                    and not re.fullmatch(r"\d+(?:MAH|W|WH|V|A|MM|CM|G|KG|GB|ML)|USB\w*|TYPE\w*|PD\d*|QI\d*|\d{4}年?", u)):
                codes.add(u)
        for m in re.findall(r"[「：:]\s*([^」：:\n]{4,60})", t):
            u = _GENERIC.sub("", _norm(re.sub(r"[(（][^)）]*[)）]", "", m)))
            u = re.sub(r"\d+(?:MAH|W)|株式会社|法人番号.*|.*事業者名", "", u)
            if len(u) >= 6 and re.search(r"(?!MAH)[A-Z]{3,}", u):
                names.add(u)
    return codes, names


def _hit_recall(name: str, code: str, marks) -> bool:
    codes, names = marks
    n = _norm(name) + _norm(code.rsplit("_", 1)[-1] if "_" in code else "")
    if any(c in n for c in codes if len(c) >= 5) or any(x in _GENERIC.sub("", n) for x in names):
        return True
    toks = {_norm(t) for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]{3,}", name + " " + code.rsplit("_", 1)[-1])}
    return any(len(t) >= 5 and re.search(r"[A-Z]", t) and re.search(r"\d", t) and not re.fullmatch(r"[\d.]+(?:MAH|W|WH|V|A)|PD\d+W?|QI\d", t)
               and any(c.startswith(t) for c in codes) for t in toks)


def battery_offers(conf, con=None, cat_id: str = "battery", col: str = "mah") -> tuple[list[dict], str]:
    """プライスログのモバイルバッテリー（cat_id・仕様の列 col を変えればほかの種類も）の、いちばん新しい取得日の出品（除外語を通るもの）と、その日付。DB が無ければ空。
    con（sqlite3 の接続。run.py の --db で開いたもの）を渡せばそれを読み、閉じない。無ければ従来どおり data/prices.db を読み取り専用で開く"""
    import sqlite3
    from .specs import name_ok
    cat = next((c for c in conf.get("categories", []) if c.get("id") == cat_id), None)
    if not cat or col not in ("mah", "capacity_gb"):
        return [], ""
    own = con is None
    if own:
        db = DATA_DIR / "prices.db"
        if not db.exists():
            return [], ""
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        last = con.execute("SELECT max(last_seen) FROM items WHERE category=?", (cat_id,)).fetchone()[0]
        if not last:
            return [], ""
        cur = con.execute(
            f"SELECT * FROM items WHERE category=? AND substr(last_seen,1,10)=? AND {col} IS NOT NULL AND last_price IS NOT NULL AND affiliate_url IS NOT NULL",
            (cat_id, last[:10]))
        cols = [d[0] for d in cur.description]   # 渡された接続の row_factory に関係なく dict にする
        rows = [dict(zip(cols, x)) for x in cur]
    finally:
        if own:
            con.close()
    return [x for x in rows if name_ok(cat, x["name"])], last[:10]


_PROMO = r"送料無料|送料込み?|ポイント\d+倍|P\d+倍|\d+円OFF|OFF|クーポン|期間限定|セール|SALE|あす楽|即納|楽天\S*位|ランキング|ラッピング|実施中|新登場|新モデル|新機種|世界初|保険|保証|試験済"
_SPEC = re.compile(r"\d+(?:\.\d+)?\s*(?:mAh|Wh|W)(?![A-Za-z])|[A-Za-z]+-?[A-Za-z]*\d{2,}")


def plain_name(name: str, limit: int = 60) -> str:
    """置き換えの商品に出す商品名。店の宣伝（＼55円OFF／・【最大P10倍】・(無料ラッピング実施中)・送料無料・★ など）を落とし、
    同じ語の繰り返しをまとめて limit 字に切る。括弧の中でも容量・出力・型番（[SKJ-MT500SB]・(10000mAh, 22.5W) など）で宣伝語の無いものは残す"""
    def br(m):
        t = m.group(0)
        return t if _SPEC.search(t) and not re.search(_PROMO, t) else " "
    s = re.sub(r"[＼\\][^／/＼\\]{0,40}[／/]", " ", name)
    s = re.sub(r"【[^】]*】|\[[^\]]*\]|[《≪][^》≫]*[》≫]", br, s)
    s = re.sub(r"[（(][^）)]*[）)]", lambda m: " " if re.search(_PROMO, m.group(0)) else m.group(0), s)
    s = re.sub(r"[★☆◆◇■□●○♪]|" + _PROMO.split("|OFF|")[0], " ", s)
    s = re.sub(r"^\s*人気", "", s)
    seen, out = set(), []
    for w in s.split():
        if w not in seen:
            seen.add(w)
            out.append(w)
    s = " ".join(out) or re.sub(r"\s+", " ", name).strip()
    return _fit(s, limit)


# 商品名を limit 字に収めるとき、後ろから先に落としてよい語（売り文句・対応機種の列挙・認証の表記）。容量・出力は値段の横に別に出している
_FILLER = re.compile(r"(?:超)?(?:大容量|軽量|小型|薄型|コンパクト|急速|急速充電|高速充電|持ち運び|新品|名入れ|防災|防災対策|防災グッズ|防災電源|災害用|"
                     r"スマホ|スマホ充電器|携帯充電器|充電器|コード付き|コードレス|ケーブル不要|\||クーポン\S*|\S*迄|"
                     r"PSE\S*|iPhone\S*|Android|iPad\S*|AirPods\S*|MacBook|Macbook|Switch|Pro|Max|スマホ充電|ノートPCに充電可)", re.I)
# 型番らしい英数字の語（英字と数字を含む 5 字以上。MOT-MB10001・A1383NV1・HD2-MBPD45W10TGWH など）と、型番ではないもの
_MODEL = re.compile(r"(?=[A-Za-z0-9\-]*[A-Za-z])(?=[A-Za-z0-9\-]*\d)[A-Za-z0-9][A-Za-z0-9\-]{4,}")
_NOT_MODEL = re.compile(r"[\d.]+(?:mAh|Wh|W|A|V)|PD[\d.]+W?|iPhone\w*|iPad\w*|USB\w*|Type-?C\w*|Qi\d*|\d{4}|\d+(?:Pro|Max|Plus|mini|Ultra)\w*", re.I)
_COMMON_CAPS = re.compile(r"PSE|USB|PD|PPS|LED|LCD|AC|DC|PC|PL|NEW|SALE|LITE|MAX|PRO|MINI|TYPE|QI|OK", re.I)


def _model(w: str) -> bool:
    return bool(_MODEL.fullmatch(w)) and not _NOT_MODEL.fullmatch(w)


def _maker(w: str) -> bool:
    """商品名の先頭の語がメーカー名らしいか（型番・容量などの数字・「モバイルバッテリー」などの一般名・売り文句でない短い語）"""
    return (len(w) <= 12 and not re.search(r"\d", w) and not _FILLER.fullmatch(w)
            and not re.search(r"バッテリー|電源|充電|パワーバンク|[（()）]", w))


def _fit(s: str, limit: int) -> str:
    """limit 字に収める。長いときは、(1) 売り文句・対応機種の語を後ろから落とし、(2) それでも切れる位置より後ろに型番
    （とその直前の英大文字のメーカー名）があれば先頭のメーカー名の後ろ（無ければ先頭）に出してから、語の切れ目で切る。読者が「何の商品か」（メーカー名・型番）を読めるように"""
    if len(s) <= limit:
        return s
    ws = s.split()
    for i in range(len(ws) - 1, 0, -1):
        if len(" ".join(ws)) <= limit:
            break
        if _FILLER.fullmatch(ws[i]):
            if re.match(r"iPhone|iPad|Android", ws[i], re.I):   # 「iPhone 16 15」「iPhone/iPad/Android 対応」の残り
                while i + 1 < len(ws) and re.fullmatch(r"[\d/]+(?:充電)?|対応|用", ws[i + 1]):
                    del ws[i + 1]
            del ws[i]
    s = " ".join(ws)
    if len(s) <= limit:
        return s
    ws = [re.sub(r"/\d+$", "", w) for w in ws]   # 「HD2-MBPD45W10TGWH/2186」の店の番号
    move, pos = [], 0
    for i, w in enumerate(ws):
        pos += len(w) + 1
        if pos - 1 > limit - 1 and _model(w):
            if i and re.fullmatch(r"[A-Z]{3,}", ws[i - 1]) and not _COMMON_CAPS.fullmatch(ws[i - 1]) and i - 1 not in move:
                move.append(i - 1)
            move.append(i)
    if move:   # 先頭がメーカー名（とその読み「(モッテル)」）なら、その後ろに入れる（「メーカー名 → 型番 → 残り」）
        rest = [w for j, w in enumerate(ws) if j not in move]
        k = int(bool(rest) and _maker(rest[0]) and not any(not _model(ws[j]) for j in move))
        k += int(k < len(rest) and k == 1 and rest[1][:1] in "(（")
        ws = rest[:k] + [ws[j] for j in move] + rest[k:]
    s = " ".join(ws)
    if len(s) <= limit:
        return s
    cut = s.rfind(" ", 0, limit)   # 語の途中で切らない（切れる位置が前すぎるときは字数で切る）
    return (s[:cut] if cut >= limit * 2 // 3 else s[: limit - 1]) + "…"


# 置き換えの商品の価格がこの日数以上前（いちばん新しい取得日時とページの生成日時 now の差）なら「いまは違う可能性があります」と添える
STALE_DAYS = 3


def _asof(pick: list[dict], day: str, now: str = "") -> str:
    """置き換えの商品の価格を取った日時の一文（「価格は 12/11 16:18 時点のもの。」）。書き方はサイトのほかのページ（design.when）に合わせる。
    日時が読めなければ取得日（day）。now（"2026-12-20 16:14"）から STALE_DAYS 日以上前なら「〜のもので、いまは違う可能性があります。」"""
    from datetime import datetime
    from .design import when
    stamps = [x.get("last_seen") or "" for x in pick]
    w = when(stamps)
    tail = "。"
    try:
        last = max(datetime.strptime(t[:16].replace("T", " "), "%Y-%m-%d %H:%M") for t in stamps if t)
        if (datetime.strptime(now[:16], "%Y-%m-%d %H:%M") - last).total_seconds() >= STALE_DAYS * 86400:
            tail = "で、いまは違う可能性があります。"
    except ValueError:   # 日時が読めない・無い（max の空も）ときは添えない
        pass
    if w.endswith("に取得"):
        return f"価格は {w[:-3]}に取得したもの{tail}"
    return f"価格は {w}のもの{tail}" if w else (f"価格は {day} のもの。" if day else "")


def replacement_html(r: dict, offers: list[dict], day: str, marks, n_bat: int, rel: str, now: str = "") -> str:
    """モバイルバッテリーのリコール 1 件の「置き換えの商品」。仕様（容量）が読めない・条件に合う商品が無いときは空"""
    sp = battery_spec(r)
    if not sp or not offers:
        return ""
    from .site import buy_button, same_item_key, slug, yen
    ok = [x for x in offers if x["mah"] >= sp["mah"] and (sp["w"] is None or (x["watts"] or 0) >= sp["w"])
          and (not sp["wireless"] or _WIRELESS.search(x["name"])) and not _NOT_BATTERY.search(x["name"])
          and not _hit_recall(x["name"], x["item_code"], marks)]
    ok.sort(key=lambda x: (x["last_price"], x["item_code"]))
    seen, pick = set(), []
    for x in ok:
        k, k2 = same_item_key(x), (x["shop"], x["mah"], x["watts"], x["last_price"])   # 店違いの同じ型番・同じ店の同じ仕様と値段はまとめる
        if k not in seen and k2 not in seen:
            seen.update((k, k2))
            pick.append(x)
        if len(pick) == REPL:
            break
    if not pick:
        return ""
    cond = f"容量 {sp['mah']:,}mAh 以上" + (f"・出力 {sp['w']:g}W 以上" if sp["w"] else "") + ("・ワイヤレス充電" if sp["wireless"] else "")
    lis = "".join(
        f'<li><a href="{rel}item/{slug(x["item_code"])}/index.html">{e(plain_name(x["name"]))}</a><br>'
        f'<b>{yen(x["last_price"])}</b>（{x["mah"]:,}mAh' + (f'・{x["watts"]:g}W' if x["watts"] else "")
        + f'・{e(x["shop"])}・{"送料込" if x["postage_included"] else "送料別"}） {buy_button(x)}</li>' for x in pick)
    return ('<h2>置き換えの商品</h2>'
            f'<p class="muted small">{e(_asof(pick, day, now))}選び方：{e(cond)}で、消費者庁のモバイルバッテリーのリコール（{n_bat}件）の型番・商品名に当たらない、'
            f'プライスログに載っている商品を安い順に（容量・出力は商品名から読み取ったもの。ケーブル内蔵・AC一体型などほかの条件は比べていない）。後継品・交換品という意味ではありません。</p>'
            f'<ul class="repl">{lis}</ul>')


_WH = re.compile(r"(?<![\d.])(\d{2,4}(?:\.\d)?)\s*Wh(?![A-Za-z])")


def is_portable(r: dict) -> bool:
    return any("ポータブル電源" in str(r.get(k) or "") for k in ("title", "product"))


def portable_wh(r: dict) -> float | None:
    """ポータブル電源のリコールの題名・商品名・対象の特定情報に書いてある容量（Wh）。型番ごとに違うときは大きいほう。書いてなければ None"""
    t = " ".join(str(r.get(k) or "") for k in ("title", "product", "target_info"))
    wh = [float(x) for x in _WH.findall(t)]
    wh = [x for x in wh if 100 <= x <= 5000]
    return max(wh) if wh else None


def portable_html(r: dict, offers: list[dict], day: str, marks, n_pp: int, rel: str, now: str = "") -> str:
    """ポータブル電源のリコール 1 件の「置き換えの商品」（容量 Wh が同じかそれ以上）。容量が書いてない・合う商品が無いときは空"""
    wh = portable_wh(r)
    if not wh or not offers:
        return ""
    from .site import buy_button, same_item_key, slug, yen
    ok = [x for x in offers if x["capacity_gb"] >= wh and not _hit_recall(x["name"], x["item_code"], marks)]
    ok.sort(key=lambda x: (x["last_price"], x["item_code"]))
    seen, pick = set(), []
    for x in ok:
        k, k2 = same_item_key(x), (x["shop"], x["capacity_gb"], x["last_price"])
        if k not in seen and k2 not in seen:
            seen.update((k, k2))
            pick.append(x)
        if len(pick) == REPL:
            break
    if not pick:
        return ""
    lis = "".join(
        f'<li><a href="{rel}item/{slug(x["item_code"])}/index.html">{e(plain_name(x["name"]))}</a><br>'
        f'<b>{yen(x["last_price"])}</b>（{x["capacity_gb"]:g}Wh'
        + f'・{e(x["shop"])}・{"送料込" if x["postage_included"] else "送料別"}） {buy_button(x)}</li>' for x in pick)
    return ('<h2>置き換えの商品</h2>'
            f'<p class="muted small">{e(_asof(pick, day, now))}選び方：容量 {wh:g}Wh 以上で、消費者庁のポータブル電源のリコール（{n_pp}件）の型番・商品名に当たらない、'
            f'プライスログに載っている商品を安い順に（容量は商品名から読み取ったもの。出力・コンセントの数は比べていません）。後継品・交換品という意味ではありません。</p>'
            f'<ul class="repl">{lis}</ul>')


# ---- 1 件のページの「近いリコール」（同じ事業者・同じ種類・同じ理由）
KIN = 6               # 1 つの見出しに出す件数
# 題名・商品名の言い方から分ける種類。上から順に見て、最初に当たったもの。どれにも当たらないものは種類を決めない（無理に寄せない）
_KINDS = {
    "food": [(n, re.compile(p)) for n, p in (
        ("健康食品", r"健康食品|サプリ|機能性表示食品|栄養機能食品|プロテイン|青汁"),
        ("めん類", r"うどん|そば(?!粉|茶)|ラーメン|らーめん|冷麺|そうめん|ひやむぎ|にゅうめん|春雨|パスタ|スパゲッ|焼きそば|中華麺"),
        ("アイス・ジェラート", r"アイスクリーム|アイスキャンデ|ジェラート|アイスバー|シャーベット"),
        ("菓子", r"菓子|クッキー|ケーキ|チョコ|ショコラ|グミ|せんべい|煎餅|あられ|おかき|柿の種|かりんとう|クラッカー|ビスケット|サブレ|マドレーヌ|フィナンシェ|ボーロ|饅頭|まんじゅう|大福|モナカ|もなか|最中|羊羹|どら焼"
                 r"|プリン(?!ト)|ティラミス|バウム|ウエハース|ゼリー|キャンディ|飴|ラムネ|スナック|かきたね|ポテトチップ|フルーツクランチ|グラノーラ|クレープ|ドーナツ|マカロン|カステラ|団子|だんご"),
        ("パン", r"パン(?!粉|プキン|ケーキ|ダ)(?![ァ-ヶー])|サンドイッチ|ベーグル"),
        ("弁当・そうざい・カレー", r"弁当|惣菜|そうざい|おにぎり|おむすび|餃子|ぎょうざ|コロッケ|サラダ(?!ドレッシング)|カレー|カツ[0-9０-９P]|メンチカツ|串かつ|煮物|ロールキャベツ|竜田揚げ"),
        ("みそ・しょうゆ・たれなどの調味料", r"みそ(?!汁|落花生)|味噌(?!汁)|醤油|しょうゆ|ドレッシング|ごまドレ|ソース|たれ|ぽん酢|ポン酢|調味料|香辛料|スパイス|チリパウダー|コチュジャン|ケチャップ|マヨネーズ|つゆ|割り下|ラー油"),
        ("飲料・お茶", r"清涼飲料|飲料|ジュース|天然水|サイダー|ひやしあめ|せん茶|煎茶|緑茶|紅茶|番茶|玄米茶|高瀬茶|ルイボスティー|茶の葉|あまざけ|甘酒|ドリンク"),
        ("果物・野菜・ナッツの加工品", r"ジャム|JAM|マーマレード|ドライフルーツ|デーツ|あんず|なつめ|トマト缶|コーン(?![ァ-ヶー])|菜の花|ほうれん草|ブロッコリー|だいこん|れんこん|オニオンリング|ナッツ|落花生|果実加工|干しいも|干し芋"),
        ("漬物・キムチ", r"キムチ|漬物|一夜漬け|梅干|うめぼし|たくあん|高菜|たかな"),
        ("肉・肉の加工品", r"鶏|若どり|合鴨|牛肉|牛タタキ|豚肉|豚肩|ソーセージ|ウィンナー|ハム(?!スター)|(?<!鯨)ベーコン|ステーキ|ハンバーグ|焼豚|チャーシュー|加工肉|山羊|ジャーキー|馬刺"),
        ("魚・海産物", r"かつお|鰹|まぐろ|ツナ|さば|サバ|鮭|サーモン|イカ|ガニ(?!ッ)|むきふぐ|フグ|生かき|刺身|ちりめん|しらす|数の子|もずく|明太子|たらこ|ちくわ|かまぼこ|水産加工|わかめ|ひじき|のり佃煮|海苔|ほたて"),
        ("チーズ・乳製品", r"チーズ|ヨーグルト|牛乳|クロテッドクリーム|クローテッドクリーム"),
    )],
    "health": [(n, re.compile(p)) for n, p in (
        ("シャンプー・せっけんなど", r"シャンプー|トリートメント|リンス|石けん|石鹸|ソープ|ウォッシュ|ヘアミルク|洗い流し"),
        ("薬・検査薬", r"錠|カプセル|散「|散\(|注(?:射用|\d)|皮下注|内用剤|塩酸塩|酢酸塩|点眼|ヘパリン|デルモゾール|テクネ|アルブミン|軟膏|テープ|胃腸薬|整腸薬|ドルドミン"),
        ("化粧品", r"化粧|美容液|リップ|口紅|マスカラ|ローション|クリーム(?!剤)|コンシーラー|メイク|乳液|(?<!防毒)マスク|ジェル|香水|染毛|ネイル"),
    )],
    "kaden": [(n, re.compile(p, re.I)) for n, p in (
        ("製氷機の部品", r"製氷"), ("ドライヤー", r"ドライヤー"), ("ヘアアイロン", r"ヘアアイロン|髪ごて|ストレートアイロン|ブラシアイロン"), ("電気ケトル", r"ケトル"), ("サーキュレーター", r"サーキュレーター"),
        ("蓄電システム・無停電電源装置", r"家庭用蓄電システム|無停電電源"), ("暖房器具・加湿器", r"ストーブ|ヒーター|加湿器"),
        ("充電器・ACアダプター・電源タップ", r"タップ|ワイヤレス充電器|PD 充電器|USB\S*充電器|USB ?チャージャー|スマートフォン用充電器|ACアダプター|充電器（モバイル|充電器："),
    )],
    "vehicle": [(n, re.compile(p)) for n, p in (
        ("乗用車", r"^乗用車"), ("バイク", r"^バイク"), ("ヘルメット", r"ヘルメット"), ("自転車・電動キックボード", r"自転車|電動キックボード"),
        ("車の部品・タイヤ", r"タイヤ|バッテリ|部品"))],
}
_WHY = [(n, re.compile(p)) for n, p in (
    ("アレルゲンの表示欠落", r"アレルゲン|アレルギー"), ("賞味期限・消費期限の誤表示など", r"(?:賞味|消費)期限"), ("カビ", r"カビ|かび|黴"), ("異物混入", r"異物|混入"),
    ("細菌・酵母など", r"細菌|大腸菌|酵母|耐熱性菌|カンピロ|サルモネラ|微生物"), ("保存温度の逸脱", r"-18℃|温度|要冷蔵"),
    ("無許可の製造など", r"許可"))]


def _maker_of(r: dict) -> str:
    """題名に書いてある事業者（「事業者「商品名」」の形。車とバイクは「乗用車（メーカー　車名）」）。読み取れなければ空"""
    t = _main_title(r)
    m = re.match(r"^(?:乗用車|バイク)（([^\s　）]+(?: Japan)?)", t) or re.match(r"^([^「]{2,40}?)(?:（[^「]*）)?「", t)
    return re.sub(r"^(?:株式会社|有限会社)|(?:株式会社|有限会社)$", "", m.group(1).strip()).strip() if m else ""


def _makers_of(r: dict) -> list[str]:
    """題名の事業者を 1 社ずつに分けたもの（「本田技研工業、デンヨー、小松製作所、スーパー工業「…」」は 4 社。読点だけで分ける）"""
    mk = _maker_of(r)
    ps = [re.sub(r"^(?:株式会社|有限会社)|(?:株式会社|有限会社)$", "", x.strip()).strip() for x in mk.split("、")]
    return ps if len(ps) > 1 and all(len(x) >= 2 for x in ps) else ([mk] if mk else [])


def _kind_of(r: dict) -> str:
    """製品の種類（見出しに出す名前）。商品名と、題名の「」より後ろだけを見る（「〇〇醤油店「漬物」」の事業者名で決めない）"""
    if is_portable(r):
        return "ポータブル電源"
    if is_battery(r):
        return BATTERY[1]
    t = _main_title(r)
    s = t if re.match(r"乗用車|バイク|タイヤ", t) else (t[t.find("「"):] if "「" in t else t)
    s = re.sub(r"」（[^「」]*(?:販売|店)[^「」]*）\s*$", "」", s)   # 「（〇〇パン店で販売）」の店の名前も見ない
    return next((n for n, p in _KINDS.get(slug_of(r), []) if p.search(s)), "")


def _cut_why(r: dict) -> str:
    """理由の短い形（30 字まで。括弧は閉じる）"""
    t = re.sub(r"\s+", " ", scrub_contacts(str(r.get("reason") or ""))).strip()
    return t if len(t) <= 30 else close_cut(t[:29], 32)


def _near(xs: list, r: dict, n: int) -> list:
    """対応開始日の順に並んだ xs のうち、r の前後 n 件。最新の n 件に固定しないので、どのリコールにもほかのページからのリンクが付く"""
    i = next(k for k, x in enumerate(xs) if x["rcl"] == r["rcl"])
    a = max(0, min(i - n // 2, len(xs) - n - 1))
    return [x for x in xs[a:a + n + 1] if x["rcl"] != r["rcl"]]


def kin_of(rs: list[dict]):
    """リコール → [(見出し, [ほかのリコール])] を返す関数。同じ事業者 → 同じ種類（種類が決まらなければ同じ理由 → 同じ区分の前後）の順"""
    by, own, keys = {}, {}, {}   # own は、その見出しが 1 番目に使われるリコールだけ（互いにリンクが付くように、2 件以上あればこちらから選ぶ）
    for r in rs:
        sl, why = slug_of(r), str(r.get("reason") or "")
        mks, kd = _makers_of(r), _kind_of(r)
        keys[r["rcl"]] = [[("m", mk) for mk in mks], ("k", sl, kd) if kd else None,
                          ("w", sl, next((n for n, p in _WHY if p.search(why)), "")) if sl == "food" else None, ("c", sl)]
        for k in keys[r["rcl"]][0] + keys[r["rcl"]][1:]:
            if k and k[-1]:
                by.setdefault(k, []).append(r)
        own.setdefault(next(k for k in keys[r["rcl"]][1:] if k and k[-1]), []).append(r)

    def f(r: dict) -> list[tuple[str, list[dict]]]:
        out, seen = [], {r["rcl"]}
        mks, *rest = keys[r["rcl"]]
        for mk in mks:   # 事業者が何社か並ぶリコールは、1 社ずつ見出しを立てる（ほかのリコールがある会社だけ）
            if len(by[mk]) > 1:
                xs = _near(by[mk], r, KIN)
                out.append((f"{mk[1]}のほかのリコール", xs))
                seen |= {x["rcl"] for x in xs}
        for k in rest:
            if not k or not k[-1]:
                continue
            xs = next((xs for g in (own, by) if len(xs := [x for x in g.get(k, []) if x["rcl"] not in seen or x is r]) > 1 and r in xs), [])
            if xs:
                name = {"k": f"{k[-1]}のほかのリコール", "w": f"同じ理由（{k[-1]}）のほかの{LABEL[slug_of(r)]}のリコール",
                        "c": f"{LABEL[slug_of(r)]}のほかのリコール"}[k[0]]
                out.append((f"{name}（対応開始日が近いもの）", _near(xs, r, KIN)))
                break
        return out
    return f


def _desc_title(r: dict) -> str:
    """description に書く題名。70 字を超えたら切り、括弧は閉じる（公式の題名で閉じ忘れている括弧も）"""
    title = scrub_contacts(_main_title(r))
    return close_cut(title[:70], 73) if len(title) > 70 else title + "".join(c for _, c in reversed(open_brackets(title)))


def _desc(r: dict) -> str:
    title = scrub_contacts(_main_title(r))
    title = title + "".join(c for _, c in reversed(open_brackets(title)))
    what = "理由・対応方法" + ("・JAN" if r.get("jan") or r.get("jan_check_ng") else "")   # JAN の無いリコールには書かない
    d = f"{title}。{what}と、消費者庁リコール情報サイトの公式の案内へのリンク。"
    return d if len(d) <= 120 else f"{_desc_title(r)}のリコール。{what}と公式の案内へのリンク。"


def _desc_same(r: dict, same_day: bool) -> str:
    """題名が同じリコールが 2 件以上あるとき・題名が短いときの description。そのリコールに書いてあること（機種・商品名・対応開始日・理由・対応方法。
    対応開始日も同じなら管理番号）で分ける"""
    from .site import _fit_names
    one = lambda s: re.sub(r"\s+", " ", scrub_contacts(str(s or ""))).strip()
    title, names = scrub_contacts(_main_title(r)), re.findall(r"「([^」]+)」", str(r.get("product") or ""))
    m = re.search(r"^機種[ \t\u3000]*：(.+)$", str(r.get("target_info") or ""), re.M)
    # 商品名が題名のどこにも無いとき（題名と商品名が食い違う届け出がある）は、商品名も書く
    what = one(m.group(1)) if m else _fit_names([one(n) for n in names], 40) if names and not any(n in title for n in names) else ""
    mark = [f'対応開始日 {r["start_date"]}'] if r.get("start_date") else []
    if same_day or not mark:
        mark.append(f'管理番号 {int(r["rcl"])}')
    head = f"{_desc_title(r)}のリコール（{'・'.join(mark)}）。" + (f"対象：{what}。" if what else "")
    act, link = f"対応：{one(r['action'])}。" if r.get("action") else "", "公式の案内へのリンク付き。"
    why, room = one(r.get("reason")), 120 - len(head) - len(act) - len("理由：。")
    if why and room >= 10:
        head += f"理由：{why}。" if len(why) <= room else f"理由：{why[:room - 1]}…。"
    d = head + act
    return d + link if len(d + link) <= 120 else d


def _short_title(title: str, unique: bool) -> str:
    """1 件のページの title・パンくずに使う短い題名。30 字を超えるときだけ切る。
    切ったところで括弧が閉じないときは、次の順で、括弧の閉じた形にする：
    題名が 40 字以内で同じ題名がほかに無ければ全部書く（「（リコール情報）」を足して 48 字以内）→ 後ろに商品名の「」があれば、店名などの（）を省く
    → 括弧の中の「、」の切れ目までで「など」 → 後ろの（）の補足を省く → 途中で切って閉じる"""
    if len(title) <= 30:
        return title
    p = title.rfind("（", 0, 30)
    t = title[:p] if p >= 12 else title[:29] + "…"
    st = open_brackets(t)
    if not st:
        return t
    if all(c == "」" for _, c in st):  # 「」だけが開いているときは、これまでどおり閉じるだけ
        return t + "」" * len(st)
    if unique and len(title) <= 40 and not open_brackets(title):
        return title
    i, close = st[0]
    if close == "）":
        depth = end = 0
        for k in range(i, len(title)):
            depth += (title[k] in "（(") - (title[k] in "）)")
            if not depth:
                end = k + 1
                break
        if end and title[end:end + 1] == "「" and len(title) - (end - i) <= 40:
            return _short_title(title[:i] + title[end:], unique)
    k = title.rfind("、", st[-1][0], 37 if unique else 27)
    if k < 0 and close == "）" and i >= 12:  # 後ろの「(東京駅で販売)」のような補足は、途中で切らずに省く
        return title[:i]
    t = title[:k] + "など" if k > 0 else title[:28].rstrip("、・ 　") + "…"
    return t + "".join(c for _, c in reversed(open_brackets(t)))


def detail_pages(conf, data, write, updated, items: dict | None = None, con=None) -> list[str]:
    """1 件ごとのページ（/recall/<区分>/r<管理番号>/）を作り、サイトマップに入れるパスを返す。

    全件に作る（ユーザーの決定 2026-12-20。DETAIL_ALL）。JAN がカタログの商品と一致したものは、その商品と同じ種類のほかの商品も出す。中身：リコールの内容（公式どおり）→ 一致した商品 → 同じ種類のほかの商品
    （「後継」とは書かない）→ 近いリコール（同じ事業者・同じ種類・同じ理由。kin_of）→ 同じ区分の新しいリコール
    """
    from .site import page
    items = catalog_items() if items is None else items
    rs, got = data["recalls"], data["updated"]
    hits = {r["rcl"]: [items[j] | {"jan": j} for j in r.get("jan", []) if j in items] for r in rs}
    made = [r for r in rs if hits[r["rcl"]] or DETAIL_ALL]
    label, src, out = LABEL, source_line(got), []
    recalled = {j for r in rs for j in r.get("jan", [])}
    bat = [r for r in rs if is_battery(r)]
    offers, day = battery_offers(conf, con) if bat else ([], "")
    marks = _recall_marks(bat)
    pps = [r for r in rs if is_portable(r)]
    pp_offers, pp_day = battery_offers(conf, con, "portable-power", "capacity_gb") if any(portable_wh(r) for r in pps) else ([], "")
    pp_marks = _recall_marks(pps)
    from collections import Counter
    full = Counter(scrub_contacts(_main_title(r)) for r in made)
    full_day = Counter((scrub_contacts(_main_title(r)), r.get("start_date")) for r in made)
    def short(r):
        title = scrub_contacts(_main_title(r))
        return _short_title(title, full[title] == 1)
    descs, days = Counter(_desc(r) for r in made), Counter((_desc(r), r.get("start_date")) for r in made)
    dup = Counter(short(r) for r in made)   # 題名が同じリコールは title に対応開始日（同じ日もあれば管理番号）を足して分ける
    dup2 = Counter((short(r), r.get("start_date")) for r in made)
    kin_f = kin_of(made)
    kins = {r["rcl"]: kin_f(r) for r in made}
    # どの 1 件のページからもリンクされないリコールは、自分がリンクしている先（同じ事業者・種類・理由のリコール）の同じ見出しに足し返す
    linked = {x["rcl"] for ks in kins.values() for _, xs in ks for x in xs}
    newest: dict = {}
    for x in made:
        newest.setdefault(slug_of(x), []).append(x)
    for r in made:   # 「新しいリコール」の欄（下の others と同じ選び方）
        sh = {r["rcl"]} | {x["rcl"] for _, xs in kins[r["rcl"]] for x in xs}
        linked |= {x["rcl"] for x in [y for y in newest[slug_of(r)] if y["rcl"] not in sh][:OTHERS]}
    for r in made:
        if r["rcl"] in linked or not kins[r["rcl"]]:
            continue
        head, xs = kins[r["rcl"]][0]
        for x in xs:
            ks = kins[x["rcl"]]
            i = next((i for i, (h2, _) in enumerate(ks) if h2 == head), None)
            if i is None:   # 相手に同じ見出しが無ければ、その見出し（相手にも当てはまる）を足す。足しすぎないよう 2 件まで
                short_head = head.replace("（対応開始日が近いもの）", "")   # 足すのは 1 件なので「近いもの」とは書かない
                if sum(h2 == short_head for y in xs[:xs.index(x)] for h2, _ in kins[y["rcl"]]) >= 2:
                    continue
                ks.append((short_head, [r]))
            elif r not in ks[i][1]:
                ks[i] = (head, ks[i][1] + [r])
    kin = lambda r: kins[r["rcl"]]
    # 一覧へのリンクは、その行が載っている区分のページ（2 ページ目以降も）へ
    groups: dict = {}
    for x in rs:
        groups.setdefault(slug_of(x), []).append(x)
    rows_at = _anchor_paths(groups)

    def link_list(head, xs, rel):
        # 同じ題名が並ぶとき（同じ車種の別のリコールなど）に違いが分かるよう、理由も短く添える
        same = Counter(_main_title(x) for x in xs)
        why = lambda x: f'・{e(_cut_why(x))}' if (same[_main_title(x)] > 1 or full[scrub_contacts(_main_title(x))] > 1) and x.get("reason") else ""
        return (f'<h2>{e(head)}</h2><ul>' + "".join(
            f'<li><a href="{rel}{detail_path(x)}index.html">{e(scrub_contacts(_main_title(x)))}</a>（{e(x.get("start_date", ""))}{why(x)}）</li>' for x in xs) + '</ul>')

    for r in made:
        sl, path = slug_of(r), detail_path(r)
        depth, rel = path.count("/"), "../" * path.count("/")
        title = scrub_contacts(_main_title(r))
        # 読者が先に知りたい順：対応 → 対象（型番・ロット・JAN・期間）→ 理由 → 事業者 → 日付・区分。型番とロットは並べて、375px の最初の画面に入りやすく
        rows = [("対応方法", _text(r["action"]))] if r.get("action") else []
        if r.get("product") and str(r["product"]).strip() not in title:
            rows.append(("商品名", _text(r["product"])))
        if r.get("models"):
            rows.append(("型番など", e("、".join(str(x) for x in r["models"]))))
        fs = facts(r)
        rows += [(k, _text(v)) for k, v in fs if k == "ロット・製造番号"]
        if r.get("jan"):
            rows.append(("JAN", e("、".join(str(x) for x in r["jan"]))))
        rows += [(k, _text(v)) for k, v in fs if k not in ("リコール事業者名", "製造販売業者の名称", "ロット・製造番号")]
        if r.get("reason"):
            rows.append(("理由", _text(r["reason"])))
        rows += [("事業者", _text(v)) for k, v in fs if k in ("リコール事業者名", "製造販売業者の名称")]
        rows += [("対応開始日", e(r.get("start_date", ""))), ("区分", e(label[sl]))]
        rows.append(("公式の案内", f'<a href="{e(r["url"])}" target="_blank" rel="noopener">消費者庁リコール情報サイト ›</a>'
                     '<br><span class="muted small">連絡先（電話番号など）はこのページに載せていません。公式の案内で確かめてください。</span>'))
        table = '<div class="tablewrap"><table class="list rdet"><tbody>' + "".join(
            f'<tr><th>{k}</th><td>{v}</td></tr>' for k, v in rows) + '</tbody></table></div>'
        more = _more(r)
        pic = img_tag(r, rel, 120, False)
        h1 = e(title)
        if full[title] > 1:  # 同じ題名のリコールがほかにもあるページは、対応開始日（同じ日もあれば管理番号も）を h1 に添えて分ける。公式の題名は変えない
            no = f'・No.{int(r["rcl"])}' if full_day[(title, r.get("start_date"))] > 1 or not r.get("start_date") else ""
            h1 += f'<span class="muted small">（対応開始日 {e(r.get("start_date") or "不明")}{no}）</span>'
        body = ((f'<div class="caphead">{pic}<h1>{h1}</h1></div>' if pic else f'<h1>{h1}</h1>') +
                f'<p>お手元の品が対象かは、下の表の型番・ロット・期間などと、消費者庁リコール情報サイトの'
                f'<a href="{e(r["url"])}" target="_blank" rel="noopener">公式の案内 ›</a>で確かめてください。</p>'
                + table + (f'<h2>対象の特定情報・対応方法の詳細</h2>{more}' if more else ""))
        if pp_offers and is_portable(r):
            body += portable_html(r, pp_offers, pp_day, pp_marks, len(pps), rel, updated)
        elif offers and is_battery(r):
            body += replacement_html(r, offers, day, marks, len(bat), rel, updated)
        hs = hits[r["rcl"]]
        if hs:
            body += ('<h2>プライスログに載っている、JAN が同じ商品</h2>'
                     '<p class="small">この JAN の商品はプライスログの価格の一覧に載っていて、いまも売られている可能性があります。'
                     '買う前・使う前に、型番・ロット・期間などが対象に当たるかを公式の案内で確かめてください。</p><ul>' + "".join(
                f'<li><a href="{rel}{e(h["dir"])}/{e(h["fid"])}/index.html">{e(h["name"])}</a>（JAN {e(h["jan"])}）</li>' for h in hs) + '</ul>')
            seen, sibs = {h["fid"] for h in hs}, []
            for h in hs:
                for fid, name in h["sibs"]:
                    if fid not in seen and not any(j in recalled for j, it in items.items() if it["fid"] == fid and it["dir"] == h["dir"]):
                        seen.add(fid)
                        sibs.append(f'<li><a href="{rel}{e(h["dir"])}/{e(fid)}/index.html">{e(name)}</a></li>')
            if sibs:
                body += ('<h2>同じ種類のほかの商品</h2><p class="muted small">同じカタログに載っているほかの商品です（後継品・交換品という意味ではありません）。</p><ul>'
                         + "".join(sibs[:SIBS]) + '</ul>')
        shown = {r["rcl"]}
        for head, xs in kin(r):
            body += link_list(head, xs, rel)
            shown |= {x["rcl"] for x in xs}
        others = [x for x in made if slug_of(x) == sl and x["rcl"] not in shown][:OTHERS]
        if others:
            body += link_list(f"{label[sl]}の新しいリコール", others, rel)
        at = rows_at.get(r["rcl"], f"{TOP}/{sl}/")
        page_at = at.split("#")[0]
        body += (f'<p class="kall"><a href="{rel}{page_at}index.html#r{r["rcl"]}">{e(label[sl])}のリコールの一覧へ'
                 + (f'（{page_at.rstrip("/").rsplit("/", 1)[-1]}ページ目）' if page_at != f"{TOP}/{sl}/" else "") + ' ›</a></p>' + src)
        t = short(r)
        tt = f"{t}（リコール情報）"
        if dup[t] == 1 and len(tt) < 34:  # 短い題名は、ページの表にある対応方法（「その他」は除く）・理由・型番（無ければ対応開始日）を足して 40 字前後に（48 字以内）
            act = [r["action"]] if r.get("action") not in (None, "", "その他") else []
            why = ["理由"] if r.get("reason") else []
            last = "対象の型番" if r.get("models") else "対応開始日"
            for x in ((f"{t}のリコール情報（{act[0]}・理由と{last}）", f"{t}のリコール情報（{act[0]}・理由）") if act and why
                      else (f"{t}のリコール情報（{'・'.join(act + why + [last])}）",)):
                if len(x) <= 48:
                    tt = x
                    break
        if dup[t] > 1:
            tt = (f"{t}（{r['start_date']} リコール情報・No.{int(r['rcl'])}）" if dup2[(t, r.get("start_date"))] > 1 or not r.get("start_date")
                  else f"{t}（{r['start_date']} リコール情報）")
            if len(tt) > 48:  # 検索結果で切れるので、末尾の決まり文句を短くする。管理番号だけで分けられるときは日付も外す
                tt = f"{t}（リコール No.{int(r['rcl'])}）" if "・No." in tt else f"{t}（{r['start_date']} リコール）"
        desc = _desc(r)
        if descs[desc] > 1 or len(desc) < 50:  # 題名が短いリコールも、対応開始日・理由・対応方法まで書く
            desc = _desc_same(r, days[(desc, r.get("start_date"))] > 1)
        write(f"{path}index.html", page(conf, tt, body, depth, desc, updated,
                                        [("リコール情報", f"{TOP}/"), (label[sl], f"{TOP}/{sl}/"), (t, path)], noindex=True))  # 個別ページは noindex,follow（BACKLOG 0ads (1)）
        out.append(path)
    return out


_BY_JAN: dict | None = None


def _by_jan() -> dict:
    """recalls.json の JAN → リコール（最初の 1 件）と取得日。1 回だけ読む"""
    global _BY_JAN
    if _BY_JAN is None:
        d = load()
        _BY_JAN = {"updated": d["updated"] if d else "", "m": {}}
        for r in (d["recalls"] if d else []):
            for j in r.get("jan", []):
                _BY_JAN["m"].setdefault(str(j), r)
    return _BY_JAN


def _hits(jans) -> list[dict]:
    m = _by_jan()["m"]
    return list({r["rcl"]: r for j in jans if (r := m.get(str(j)))}.values())


def item_box(jans, rel: str) -> str:
    """カタログの商品ページの注意の枠（見本 docs/wip/recall-mock.html。BACKLOG 0recall 段階 2）。
    jans のどれかが recalls.json の JAN と一致したら、赤い枠とリコールの 1 件のページへのボタンを返す。一致しなければ空"""
    _by_jan()
    rs = _hits(jans)
    out = ""
    for r in rs:
        dl = [("題名", e(scrub_contacts(_main_title(r))))] + [(n, e(scrub_contacts(str(r[k])))) for k, n in (("reason", "理由"), ("action", "対応方法")) if r.get(k)]
        dl += [("開始日", e(r.get("start_date", ""))), ("JAN", e("、".join(str(j) for j in r.get("jan", []) if str(j) in {str(x) for x in jans}) or "、".join(r.get("jan", []))))]
        out += ('<div class="recall" role="note"><h3>この商品にリコール情報があります</h3><dl>'
                + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in dl) + '</dl>'
                f'<p class="note">お手元の商品が対象かどうかは、型番・ロット・期限などを<a href="{e(r["url"])}" target="_blank" rel="noopener">公式の案内</a>でご確認ください。</p>'
                f'<p class="src">出典：消費者庁リコール情報サイト（{SOURCE_URL}）の情報をもとにプライスログが加工して作成。取得日 {e(_BY_JAN["updated"])}。</p></div>'
                f'<p><a class="btn-recall" href="{rel}{detail_path(r)}index.html">リコールの内容と代わりの商品を見る（プライスログ内のページへ）</a></p>')
    return out


def list_box(items, rel: str) -> str:
    """カタログの一覧ページの小さな注意の枠（BACKLOG 0recall 段階 2）。items は一覧に載っている商品の (名前, 商品ページへの相対パス, JAN の並び)。
    JAN が recalls.json と一致した商品ごとに 1 行（商品名 → 題名・開始日 → リコールの 1 件のページ）。一致しなければ空。
    一致しない商品には何も書かない（「対象外」とは書かない）"""
    lines = []
    for name, href, jans in items:
        for r in _hits(jans):
            lines.append(f'<li><a href="{e(href)}">{e(name)}</a>：{e(scrub_contacts(_main_title(r)))}（{e(r.get("start_date", ""))}）'
                         f' <a href="{rel}{detail_path(r)}index.html">リコールの内容を見る ›</a></li>')
    if not lines:
        return ""
    # スマホの最初の画面に値段が出るように、赤い枠は残したまま 1 行（開くと商品ごとの行と出典）にする
    n = len(lines)
    return ('<details class="recall rclist" role="note"><summary>この一覧の'
            f'{f"{n}件の" if n > 1 else ""}商品にリコール情報があります<span class="rcopen">（タップで表示）</span></summary><ul>' + "".join(lines) + '</ul>'
            f'<p class="src">出典：消費者庁リコール情報サイト（{SOURCE_URL}）の情報をもとにプライスログが加工して作成。取得日 {e(_BY_JAN["updated"])}。</p></details>')


def build(conf, write, updated: str, data: dict | None = None, con=None) -> dict | None:
    """リコールのページを書く。con は価格の DB の接続（無ければ data/prices.db。置き換えの商品に使う）。返り値 {"urls": サイトマップに入れるパス, "mod": {パス: 最終更新日}, "search": 検索の行}。
    データが無ければ None（何も書かない）"""
    from .site import page
    data = data if data is not None else load()
    if not data:
        return None
    rs, got = data["recalls"], data["updated"]
    items = catalog_items()
    made = {r["rcl"] for r in rs if DETAIL_ALL or any(j in items for j in r.get("jan", []))}

    def dl(r, rel):
        return f"{rel}{detail_path(r)}index.html" if r["rcl"] in made else ""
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
    check = "お手元の品が対象か（型番・ロット・期限など）は、各行の「公式の案内」のリンク先で確かめてください。"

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
            what = "モバイルバッテリー" if sl == BATTERY[0] else f"区分「{name}」"
            # モバイルバッテリーは載せる範囲と、消費者庁の特集（一覧の照合に使ったもの）を別の段落で示す
            scope = ('<p class="small">載せているもの：題名・商品名・対象の特定情報に「モバイルバッテリー」「リチウム電池内蔵充電器」'
                     '「USBモバイル電源」「Power Bank」とあるものと、詳細ページで確かめたもの。家電製品などの区分のページにも載っています。'
                     f'消費者庁も特集「<a href="{e(BATTERY_FEATURE_URL)}" rel="noopener">モバイルバッテリー</a>」に一覧をまとめています。</p>'
                     ) if sl == BATTERY[0] else ""
            first, last = (p - 1) * PER_PAGE + 1, (p - 1) * PER_PAGE + len(chunk)
            body = (f'<h1>{e(name)}のリコール情報' + (f"（{p}ページ目）" if p > 1 else "") + '</h1>'
                    f'<p>消費者庁リコール情報サイトに載った{e(what)}のリコール{len(xs)}件を、対応開始日の新しい順に載せています'
                    + (f"（このページは{first}〜{last}件目）" if len(pages) > 1 else "") + f'。{e(check)}</p>' + scope
                    + (search_box(r_, chips(xs), f"{TOP}/{sl}/", f"{name}のリコール", len(bat) if sl == "kaden" else 0) if p == 1 and len(xs) > 20 and sl != BATTERY[0] else "")
                    + pager + _by_year(chunk, lambda r: dl(r, r_), r_) + pager
                    + f'<p class="kall"><a href="{r_}{TOP}/index.html">リコール情報の一覧へ ›</a></p>' + src)
            title = f"{name}のリコール情報の一覧（対応開始日の新しい順）" + (f"{p}ページ目" if p > 1 else "")
            # 2 ページ目からは、何ページ目の何件目かを書いて 1 ページ目と分ける
            desc = (f"{name}のリコール情報{len(xs)}件" + (f"のうち{first}〜{last}件目（{p}ページ目）" if p > 1 else "") + "を対応開始日の新しい順に掲載。リコールの理由・対応方法・型番・JANと、"
                    "消費者庁リコール情報サイトの公式の案内へのリンクを載せています。")
            crumbs = [("リコール情報", f"{TOP}/"), (name, f"{TOP}/{sl}/")] + ([(f"{p}ページ目", path)] if p > 1 else [])
            write(f"{path}index.html", page(conf, title, body, depth, desc, updated, crumbs, noindex=thin))
            if not thin:
                urls.append(path)
                mod[path] = max(str(r.get("fetched", got)) for r in chunk)
        search.append({"t": f"{name}のリコール情報", "u": f"{TOP}/{sl}/", "c": "リコール", "s": f"{len(xs)}件", "o": 1})

    # /recall/
    # モバイルバッテリーは家電製品の中から探しにくいので先頭に出す（2 列のとき「モバイルバッテ／リー」と切れないよう、語の切れ目でだけ折り返す）
    cards = "".join(f'<a class="card subtile" href="{sl}/index.html"><h3 style="word-break:keep-all">{e(label[sl]).replace("モバイル", "モバイル<wbr>")}</h3><p class="muted small">{len(groups[sl])}件</p></a>'
                    for sl in ([BATTERY[0]] if bat else []) + order)
    dates = [str(r.get("start_date", "")) for r in rs if r.get("start_date")]
    span = f"（対応開始日 {e(min(dates))}〜{e(max(dates))}）" if dates else ""
    body = ('<h1>リコール情報の一覧（家電・食品・車など）</h1>'
            f'<p>消費者庁リコール情報サイトから毎日集めたリコール情報を、区分ごとと新着順に並べています。{e(check)}</p>'
            f'<p class="muted small">いまは{len(rs)}件{span}を載せています。</p>'
            + search_box("../", chips(rs), n_bat=len(bat)) +
            # 狭い画面では区分のカードを 2 列に（1 列だと 9 枚で約 950px あり、新着が 3 画面目まで下がる）。広い画面は .cards の既定（240px 以上）のまま
            f'<h2>区分から探す</h2><div class="cards" style="grid-template-columns:repeat(auto-fit,minmax(min(240px,calc(50% - 6px)),1fr))">{cards}</div>'
            f'<h2>新着（対応開始日の新しい順）</h2>'
            + "".join(row(r, f'<a href="{slug_of(r)}/index.html" style="display:inline-block;padding:7px 0">{e(label[slug_of(r)])}</a>', dl(r, "../"), "../") for r in rs[:NEW_ROWS])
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
        search.append({"t": _main_title(r)[:80], "u": detail_path(r) if r["rcl"] in made else paths[r["rcl"]], "c": "リコール",
                       "s": f'{label[slug_of(r)]}・対応開始日 {r.get("start_date", "")}・{r.get("action", "")}',
                       "x": " ".join(dict.fromkeys(w for w in words if w.strip()))[:600], "o": 4})

    # 写真（scripts/recall_images.py が data/recall_img/ に置いたもの）を site/recall/img/ へ
    import shutil
    from .site import SITE_DIR
    (SITE_DIR / TOP / "img").mkdir(parents=True, exist_ok=True)
    for r in rs:
        f = IMG_DIR / f'{r["rcl"]}.jpg'
        if f.exists():
            shutil.copy2(f, SITE_DIR / TOP / "img" / f.name)
    write(f"{TOP}/data.json", json.dumps(search_data(rs, made, paths, label), ensure_ascii=False, separators=(",", ":")))
    # 個別ページは noindex,follow なのでサイトマップ（urls）に入れない（BACKLOG 0ads (1)）
    for path in detail_pages(conf, data, write, updated, items, con):
        mod[path] = got
    return {"urls": urls, "mod": mod, "search": search}
