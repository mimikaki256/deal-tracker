"""消費者庁リコール情報サイトから詳細ページを取り、data/recalls.json を作る（BACKLOG 0recall 段階 1）。

出典：消費者庁リコール情報サイト（https://www.recall.caa.go.jp/）。公共データ利用規約（第1.0版）に基づき、
詳細ページから項目を抜き出して加工している（表示するときは出典と加工したことを書く）。

使い方:
  python scripts/recall_fetch.py [--limit 50] [--interval 3.5] [--timeout 60] [--max-seconds 300]
                                 [--out data/recalls.json] [--save-html DIR]
  python scripts/recall_fetch.py match [--recalls data/recalls.json]   # カタログ JAN との一致を数える
  python scripts/recall_fetch.py list [--category 2] [--pages 2] [--match 正規表現] [--min-rcl N] [--max-fetch 40]
      # 区分の検索結果（掲載日の新しい順・60 件ずつ）から件名が --match に合う管理番号を拾い、詳細ページを取る
  python scripts/recall_fetch.py feature [--rcl 00000034421] [--ignore 番号,...] [--max-seconds N]
      # 消費者庁の特集ページを 1 ページだけ取り、リンク先の番号のうち recalls.json に無いものを出す（取り込まない）

- 新しい管理番号だけ取る（recalls.json にある番号・「無い」と記録した番号は取らない）。
- トップページの新着から最新の管理番号を知り、取ってある番号の手前まで新しい番号を 1 回 --limit 件まで取る。
- 続けて過去の分を新しい順に 1 回 --past-limit 件（既定 20）まで取る。どこまで見たかを recalls.json の past_cursor
  （この番号より古い番号をまだ見ていない）に残し、次回はその続きから取る。失敗した番号では止め、次回そこからやり直す。
- --max-seconds を付けると、その秒数を過ぎたら次の番号を取らずに止める（ワークフローの timeout-minutes で打ち切られて
  取った分を失わないように）。10 件取るごとにも保存する。
- 失敗しても例外で落ちない。取れなかった番号は次回また取る。何も取れなければ前回の JSON をそのまま残す。
- 連絡先（個人の電話番号などが入ることがある）は保存しない。対応方法・対象の特定情報の本文の電話番号・メールアドレスも、
  保存の前に省く（dealtracker/recall.py の scrub_contacts）。
- JSON は 1 件 1 行で書く（インデントなし。差分が件ごとの行になる）。
- list：区分の一覧（/result/index.php。1 ページ目は GET、2 ページ目からは POST の pagingHidden〔0 始まり〕）から
  管理番号と件名を拾い、件名が --match（既定はモバイルバッテリーの言い方）に合い --min-rcl 以上の番号だけ詳細ページを取る。
  キーワード検索（search=）は POST・GET とも 0 件か 302 になったので使わない（2026-12-20 実測）。
  取れなかった番号は failed_list として recalls.json に残し、次回の list で先に取る。past_cursor は動かさない。
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request

BASE = "https://www.recall.caa.go.jp"
DETAIL = BASE + "/result/detail.php?rcl={rcl}&screenkbn=01"
UA = "recall_fetch.py"  # "python-urllib" を含むと 403 になる（2026-12-19 実測）
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from dealtracker.recall import scrub_contacts  # noqa: E402
DEFAULT_OUT = os.path.join(ROOT, "data", "recalls.json")
SOURCE = "消費者庁リコール情報サイト（https://www.recall.caa.go.jp/）"


# ---------------------------------------------------------------- 取得

def fetch(url: str, timeout: float) -> tuple[int, str]:
    """(HTTP 状態, 本文)。通信の失敗は (0, 理由)。"""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:  # タイムアウト・接続エラーなど
        return 0, f"{type(e).__name__}: {e}"


LIST = BASE + "/result/index.php"
LIST_ROW = re.compile(r'detail\.php\?rcl=(\d{11})[^"]*"[^>]*>([^<]+)</a>')
MOBILE_BATTERY = (r"モバイル[・･]?バッテリー|モバイル(?:充電器|電源)|リチウム(?:イオン)?(?:電池|バッテリー)内蔵(?:型)?(?:の)?充電器"
                  r"|ポータブル(?:電源|バッテリー|充電器)|携帯(?:用)?(?:充電器|バッテリー)|パワーバンク|power ?bank")


def fetch_list(category: str, page: int, timeout: float) -> tuple[int, str]:
    """区分の一覧の page ページ目（0 始まり・60 件ずつ・掲載日の新しい順）"""
    import urllib.parse
    body = urllib.parse.urlencode({"search": "", "screenkbn": "01", "category": category, "viewCountdden": "60",
                                   "portarorder": "2", "actionorder": "0", "pagingHidden": str(page)}).encode()
    req = urllib.request.Request(LIST, data=body, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:
        return 0, f"{type(e).__name__}: {e}"


def list_rows(page_html: str) -> list[tuple[str, str]]:
    """一覧のページ → [(管理番号, 件名)]（重複なし・出てきた順）"""
    seen, out = set(), []
    for rcl, title in LIST_ROW.findall(page_html):
        if rcl not in seen:
            seen.add(rcl)
            out.append((rcl, _strip(title)))
    return out


def latest_numbers(top_html: str) -> list[int]:
    return sorted({int(n) for n in re.findall(r"rcl=(\d{11})", top_html)})


# ---------------------------------------------------------------- 読み取り

def _strip(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).replace("\u200b", "").strip()


def quill_text(js_literal: str) -> str:
    """contentsText = '...'; の中身（JS の文字列）→ Quill の ops の文字列をつなげた本文。"""
    raw = re.sub(r"\\([\"\\/'])", r"\1", js_literal)
    try:
        ops = json.loads(raw).get("ops", [])
    except Exception:
        return ""
    text = "".join(op.get("insert", "") for op in ops if isinstance(op.get("insert"), str))
    return text.replace("\u200b", "").strip()


def _quill_after(page: str, start: int) -> str:
    m = re.compile(r"contentsText\s*=\s*'((?:[^'\\]|\\.)*)'").search(page, start)
    return quill_text(m.group(1)) if m else ""


def _field_quill(page: str, cap: str) -> str:
    m = re.search(r'<span class="detail_cap"[^>]*>\s*' + re.escape(cap) + r"\s*</span>(.*?)</li>", page, re.S)
    if not m:
        return ""
    if "contentsText" in m.group(1):
        return _quill_after(page, m.start(1))
    return _strip(m.group(1))


def check_digit_ok(code: str) -> bool:
    if not code.isdigit() or len(code) not in (8, 13):
        return False
    digits = [int(c) for c in code]
    body, cd = digits[:-1], digits[-1]
    # 右端（チェックディジットの左隣）から 3,1,3,1...
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == cd


_ZEN = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}
_ZEN[0x3000] = 0x20
_ZEN[0x2010] = _ZEN[0x2011] = _ZEN[0x2212] = ord("-")  # 横棒（‐ ‑ −）

# ラベルの字の間の空白（「型　番：」。全角の空白は _ZEN で半角になっている）も許す
_sp = lambda words: "(?:" + "|".join(r"\s*".join(w) for w in words.split("|")) + ")"
_MODEL_WORDS = r"(?:対\s*象\s*)?" + _sp("製品型番|型番|品番|型式|型名|機種名|製品番号|商品番号|モデル名|モデル番号|品名番号")
_PERIOD_WORDS = _sp("販売期間|販売時期|販売開始|販売日|出荷期間|製造期間")
# 行の頭のラベル（「型番：」「■対象品番：」など）。文の途中の「型番」は拾わない。
LABEL_MODEL = re.compile(r"^[■●◆・【\[(（]?\s*" + _MODEL_WORDS + r"(?:[】\]]\s*[:：]?|[)）]?\s*[:：])\s*(.*)$")  # 【対象製品型番】SDDR-… はコロンなし
# 「機種：」は型番のほか「機種：インテリアスリッパ」のような種類名にも使われるので、値に数字がある（URL を除いて）ときだけ型番とみなす
LABEL_KISHU = re.compile(r"^[■●◆・【\[(（]?\s*(?:対\s*象\s*)?" + _sp("機種") + r"(?:[】\]]\s*[:：]?|[)）]?\s*[:：])\s*(.*)$")
LABEL_PERIOD = re.compile(r"^[■●◆・【\[(（]?\s*" + _PERIOD_WORDS + r"[】\])）]?\s*[:：]\s*(.*)$")
ANY_LABEL = re.compile(r"^\S{1,12}?\s*[:：]")
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-()/.+]*[0-9][A-Za-z0-9\-()/.+]*|[0-9][A-Za-z0-9\-()/.+]*[A-Za-z][A-Za-z0-9\-()/.+]*")


def _labelled(lines: list[str], pat: re.Pattern) -> list[str]:
    """ラベルの値。値が次の行に続く（行頭が空白）ときはつなげる。"""
    out, cur = [], None
    for raw in lines:
        st = raw.strip()
        if cur is not None and raw[:1].isspace() and st and not ANY_LABEL.match(st):
            cur.append(st)
            continue
        if cur is not None:
            out.append(" ".join(x for x in cur if x))
            cur = None
        m = pat.match(st)
        if m:
            cur = [m.group(1).strip()]
    if cur is not None:
        out.append(" ".join(x for x in cur if x))
    return [v for v in out if v]


# 値が空のラベルだけの行（「型番」「色、型番：」）。値は次の行から、型番らしい語を含む短い行が続くあいだ
# 「品番、製造期間、対象台数：」「品番　製造期間：」「型番（部品番号）・対象台数：」のように、型番のあとに続けて別の項目の名前が並ぶ見出しも同じに扱う
LABEL_MODEL_ALONE = re.compile(r"^[■●◆・【\[(（]?\s*(?:[^\s:：、]{1,4}、)?" + _MODEL_WORDS
                               + r"(?:[(（][^)）:：]{1,8}[)）])?(?:\s*[、・\s]\s*" + _sp("製造期間|製造年月|製造時期|対象台数|対象数|販売期間|JANコード|色") + r")*"
                               + r"[】\])）]?\s*[:：]?\s*$")


def _block_after_label(lines: list[str]) -> list[str]:
    out, on = [], False
    for raw in lines:
        st = raw.strip()
        if LABEL_MODEL_ALONE.match(st):
            on = True
            continue
        if on and not ANY_LABEL.match(st) and re.search(r"\d{4}年|台", st):
            # 「MX-X38 2009年1月～2012年12月 133,720台」「G71C0009S114\t\t19,343台」：期間・台数の手前の型番の部分だけ
            head = re.sub(r"\s+\d{13}$", "", re.split(r"\s+(?=(?:平成|令和)?\d[\d,]*\s*(?:年|台|個))", st, maxsplit=1)[0].strip())
            if head != st and 3 <= len(head) <= 40 and CODE.search(head) and not re.search(r"年|台", head):
                out.append(head)
                continue
        if on and len(st) <= 40 and not ANY_LABEL.match(st) and CODE.search(st) and not re.search(r"\d{4}年|台", st):
            out.append(re.sub(r"\s+\d{13}$", "", st))  # 「DS-603(LH)\t\t4983771592577」の JAN は jan に入るので型番の欄からは外す
            continue
        on = False
    return out


def _table_column(lines: list[str], word: str) -> list[str]:
    """見出し行（「品名  型番  JANCD ...」）とタブ区切りの行からなる表の、その列の値。"""
    out, col = [], None
    for raw in lines:
        st = raw.strip()
        if "\t" not in st:
            cells = re.split(r"\s{2,}", st)
            col = next((i for i, c in enumerate(cells) if c.strip(":： ") == word), None) if len(cells) >= 3 else None
            continue
        if col is not None:
            cells = st.split("\t")
            if col < len(cells) and cells[col].strip():
                out.append(cells[col].strip())
    return out


def _balanced(c: str) -> list[str]:
    """かっこが片側だけの語（「DLCDB19134(AC」「JD50463859)」）は、かっこで切って数字を含むところだけ残す。
    両側そろっている語（「ABC-1(W)」）はそのまま。"""
    if c.count("(") == c.count(")") and not c.startswith(")"):
        return [c]
    return [x for x in re.split(r"[()]", c) if re.search(r"\d", x)]


def parse_target(text: str) -> dict:
    """対象の特定情報 → 型番・JAN・販売期間。書いてあるとおりの文字列を残す（推測で補わない）。

    models: ラベル・表の列の値（書いてあるまま）。model_codes: その中の英数字の型番らしい語（照合用）。
    jan: チェックディジットが合う 13 桁・8 桁。jan_check_ng: JAN と書いてあるのに桁数・チェックディジットが合わないもの。
    """
    # 丸数字などを崩さないよう、全角の数字・英字・記号だけ半角にする（NFKC は ①→1 になるので使わない）
    norm = text.translate(_ZEN)
    lines = [ln.rstrip() for ln in norm.splitlines() if ln.strip()]
    lab = _labelled(lines, LABEL_MODEL)
    lab += [v for v in _labelled(lines, LABEL_KISHU) if re.search(r"\d", re.sub(r"https?://\S+", "", v))]
    # 値が次の行に字下げで続く形は _labelled が拾っているので、そこに無い行だけ足す
    models = (lab + [v for v in _block_after_label(lines) if not any(v in m for m in lab)]
              + _table_column(lines, "型番") + _table_column(lines, "品番"))
    periods = _labelled(lines, LABEL_PERIOD) + _table_column(lines, "販売期間")
    codes: list[str] = []
    for v in models:
        v = re.sub(r"https?://\S+|[\w.-]+\.(?:com|jp|net)\S*", " ", v)
        # 英大文字の記号と数字のあいだの空白（「TS 440」）は 1 つの型番。分けると数字だけ（440）が型番になり誤一致のもと
        v = re.sub(r"(?<![A-Za-z0-9\-])([A-Z]{1,4}) (\d{2,6})(?![A-Za-z0-9\-.])", r"\1\2", v)
        # ロット番号（「ロットNo.170621」）は型番ではない。「JAN4901810476916」の JAN は型番の一部ではない（JAN は jan に入る）
        v = re.sub(r"ロット\s*(?:No\.?|番号)?\s*[:：]?\s*[A-Za-z0-9\-]+", " ", v, flags=re.I)
        v = re.sub(r"JAN\s*[:：]?\s*(?=\d)", " ", v, flags=re.I)
        for c in CODE.findall(v):
            for c in _balanced(c):
                c = c.strip("-./")
                if (len(c) >= 3 and not re.fullmatch(r"\d{8}|\d{13}|\d{4}", c) and c not in codes
                        and not re.fullmatch(r"[\d.]+(?:mAh|Wh|V|W|A|L|mL|GB|TB|MB|mm|cm|kg|g)", c, re.I)):  # 容量・電圧（「10000mAh」「0.8L」）は型番ではない
                    codes.append(c)
    jan, jan_ng = [], []
    has_jan_word = re.search(r"JAN|バーコード|EAN", norm, re.I) is not None
    for m in re.finditer(r"(?<!\d)(\d[\d\- ]{6,16}\d)(?!\d)", norm):
        code = re.sub(r"[\- ]", "", m.group(1))
        if len(code) == 13 or (len(code) == 8 and has_jan_word):
            # 13 桁は JAN の言葉があるか、日本の JAN（45・49 始まり）のとき。8 桁は JAN の言葉があるときだけ。
            if len(code) == 13 and not has_jan_word and not code.startswith(("45", "49")):
                continue
            if check_digit_ok(code):
                if code not in jan:
                    jan.append(code)
            elif has_jan_word and code not in jan_ng:
                jan_ng.append(code)
        elif len(code) in (12, 14) and has_jan_word and re.search(r"JAN[^\n]{0,12}$", norm[:m.start()], re.I):
            if code not in jan_ng:
                jan_ng.append(code)
    return {"models": models, "model_codes": codes, "jan": jan, "jan_check_ng": jan_ng, "sale_periods": periods}


def to_iso(s: str) -> str:
    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", unicodedata.normalize("NFKC", s))
    return f"{int(m[1]):04d}-{int(m[2]):02d}-{int(m[3]):02d}" if m else s.strip()


def parse_detail(page: str, rcl: str) -> dict | None:
    m = re.search(r"管理番号：\s*(\d{11})", page)
    if not m or m.group(1) != rcl:
        return None
    crumbs = re.findall(r'<nav id="topic_path">(.*?)</nav>', page, re.S)
    lis = [_strip(x).replace("\xa0>\xa0", "").rstrip(">").strip()
           for x in re.findall(r"<li>(.*?)</li>", crumbs[0], re.S)] if crumbs else []
    category = lis[1] if len(lis) > 2 else ""
    tm = re.search(r'<div class="detail_title">\s*<h3>(.*?)</h3>.*?<p>(.*?)</p>', page, re.S)
    title = _strip(tm.group(1)) if tm else ""
    reason = _strip(tm.group(2)) if tm else ""
    action = title.rsplit(" - ", 1)[1] if " - " in title else ""
    nm = re.search(r'<span class="detail_cap">商品名</span>\s*<span class="detail_text">(.*?)</span>', page, re.S)
    target = _field_quill(page, "対象の特定情報")
    refs = []
    rm = re.search(r'<span class="detail_cap">参照情報</span>(.*?)</li>', page, re.S)
    if rm:
        for href in re.findall(r'href="([^"]+)"', rm.group(1)):
            refs.append(html.unescape(href))
    rec = {
        "rcl": rcl,
        "category": category,
        "title": title,
        "product": _strip(nm.group(1)) if nm else "",
        "reason": reason,
        "action": action,
        "action_detail": _field_quill(page, "対応方法"),
        "start_date": to_iso(_field_quill(page, "対応開始日")),
        "target_info": target,
        "references": refs,
        "url": DETAIL.format(rcl=rcl),
    }
    rec.update(parse_target(target))
    return rec


# ---------------------------------------------------------------- 保存

def load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("recalls"), list):
            return d
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"[recall] 既存の {path} が読めない（{e}）。上書きしない", file=sys.stderr)
        raise SystemExit(0)
    return {"source": SOURCE, "note": "", "updated": "", "recalls": [], "not_found": []}


def save(path: str, data: dict) -> None:
    """1 件 1 行（インデントなし）で書く。連絡先の電話番号・メールアドレスは本文から省いてから書く"""
    data["recalls"].sort(key=lambda r: r["rcl"], reverse=True)
    data["not_found"] = sorted(set(data.get("not_found", [])), reverse=True)
    for r in data["recalls"]:
        for k in ("target_info", "action_detail"):
            if r.get(k):
                r[k] = scrub_contacts(r[k])
    dump = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":"))
    head = {k: v for k, v in data.items() if k not in ("recalls", "not_found")}
    lines = ["{" + ",".join(f"{dump(k)}:{dump(v)}" for k, v in head.items()) + ',"recalls":[']
    lines += [dump(r) + ("," if i < len(data["recalls"]) - 1 else "") for i, r in enumerate(data["recalls"])]
    lines += ['],"not_found":' + dump(data["not_found"]) + "}"]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)


def run(args) -> int:
    t0 = time.monotonic()  # --max-seconds はトップページの取得も含めて数える
    data = load(args.out)
    data["source"] = SOURCE
    data["note"] = "消費者庁リコール情報サイトの詳細ページから項目を抜き出して加工したもの（公共データ利用規約 第1.0版）"
    known = {r["rcl"] for r in data["recalls"]} | set(data.get("not_found", []))
    status, top = fetch(BASE + "/", args.timeout)
    nums = latest_numbers(top) if status == 200 else []
    if not nums:
        print(f"[recall] トップページが取れない（{status} {top[:80] if status == 0 else ''}）。前回のまま", file=sys.stderr)
        return 0
    newest = nums[-1]
    today = dt.date.today().isoformat()
    added = failed = missing = tried = 0
    stop = False

    def get(rcl: str) -> None:
        nonlocal added, failed, missing, tried, stop
        time.sleep(args.interval)
        tried += 1
        st, page = fetch(DETAIL.format(rcl=rcl), args.timeout)
        if st != 200:
            failed += 1
            print(f"[recall] {rcl} 失敗 {st} {page[:80] if st == 0 else ''}", file=sys.stderr)
            if st in (403, 429, 503):
                print("[recall] 断られたので止める", file=sys.stderr)
                stop = True
            return
        if args.save_html:
            os.makedirs(args.save_html, exist_ok=True)
            with open(os.path.join(args.save_html, rcl + ".html"), "w", encoding="utf-8") as f:
                f.write(page)
        try:
            rec = parse_detail(page, rcl)
        except Exception as e:
            failed += 1
            print(f"[recall] {rcl} 読み取り失敗 {e}", file=sys.stderr)
            return
        if rec is None:
            missing += 1
            data.setdefault("not_found", []).append(rcl)
            known.add(rcl)
            return
        rec["fetched"] = today
        data["recalls"].append(rec)
        known.add(rcl)
        added += 1
        if added % 10 == 0:  # 途中で打ち切られても、取った分は残す
            data["updated"] = today
            save(args.out, data)

    def timed_out() -> bool:
        if args.max_seconds and time.monotonic() - t0 > args.max_seconds:
            print(f"[recall] {args.max_seconds:.0f} 秒を過ぎたので止める", file=sys.stderr)
            return True
        return False

    # 1) 新しい番号：最新から、取ってある番号（または過去分の続きの位置）まで。--limit 件まで
    cursor = int(data.get("past_cursor") or 0)
    if not cursor:
        cursor = min((int(r) for r in known), default=newest + 1)
    floor = cursor - 1  # 取ってある範囲のすき間（前回の失敗）も、取ってある番号は数えずに飛ばしてやり直す
    n = newest
    new_tried = 0
    while new_tried < args.limit and n > floor and not stop:
        rcl = f"{n:011d}"
        n -= 1
        if rcl in known:
            continue
        if timed_out():
            stop = True
            break
        before = tried
        get(rcl)
        new_tried += tried - before
    # 2) 過去の分：前回どこまで見たか（past_cursor）の続きから古い方へ --past-limit 件まで。
    #    失敗した番号は飛ばさず、次回そこからやり直す（past_cursor を進めない）
    p = cursor - 1
    past_tried = 0
    while past_tried < args.past_limit and p > 0 and not stop:
        rcl = f"{p:011d}"
        if rcl in known:
            p -= 1
            cursor = p + 1
            continue
        if timed_out():
            break
        before_fail = failed
        get(rcl)
        past_tried += 1
        if failed > before_fail:
            break  # 失敗した番号から次回やり直す
        p -= 1
        cursor = p + 1
    if data.get("past_cursor") != f"{cursor:011d}":
        data["past_cursor"] = f"{cursor:011d}"
        if not (added or missing):
            save(args.out, data)
    if added or missing:
        data["updated"] = today
        save(args.out, data)
    oldest = min((r["rcl"] for r in data["recalls"]), default="-")
    print(f"[recall] 最新 {newest:011d} 試行 {tried} 追加 {added} 無い番号 {missing} 失敗 {failed} 合計 {len(data['recalls'])}"
          f"（いちばん古い番号 {oldest}・過去分は {cursor:011d} の手前から次回）")
    return 0


def run_list(args) -> int:
    """区分の一覧から件名が --match に合う番号を拾い、まだ無い番号の詳細ページを取る"""
    t0 = time.monotonic()  # --max-seconds は一覧の取得も含めて数える
    data = load(args.out)
    known = {r["rcl"] for r in data["recalls"]} | set(data.get("not_found", []))
    pat = re.compile(args.match, re.I)
    pages = added = missing = failed = 0
    want: list[str] = [r for r in data.get("failed_list", []) if r not in known]
    for pg in range(args.start_page, args.start_page + args.pages):
        if pages:
            time.sleep(args.interval)
        pages += 1
        st, body = fetch_list(args.category, pg, args.timeout)
        rows = list_rows(body) if st == 200 else []
        if not rows:
            print(f"[recall] 一覧 {pg} ページ目が取れない（{st} {body[:80] if st == 0 else ''}）", file=sys.stderr)
            break
        for rcl, title in rows:
            if int(rcl) >= args.min_rcl and pat.search(title) and rcl not in known and rcl not in want:
                want.append(rcl)
        if int(rows[-1][0]) < args.min_rcl:
            break
    print(f"[recall] 一覧 {pages} ページ・件名が合う未取得の番号 {len(want)}: {' '.join(want)}")
    today = dt.date.today().isoformat()
    fails: list[str] = []
    for i, rcl in enumerate(want):
        if i >= args.max_fetch or (args.max_seconds and time.monotonic() - t0 > args.max_seconds):
            fails.extend(want[i:])  # 残りは次回（failed_list）
            break
        time.sleep(args.interval)
        pages += 1
        st, page = fetch(DETAIL.format(rcl=rcl), args.timeout)
        if st != 200:
            failed += 1
            fails.append(rcl)
            print(f"[recall] {rcl} 失敗 {st} {page[:80] if st == 0 else ''}", file=sys.stderr)
            if st in (403, 429, 503):
                fails.extend(want[i + 1:])
                break
            continue
        if args.save_html:
            os.makedirs(args.save_html, exist_ok=True)
            with open(os.path.join(args.save_html, rcl + ".html"), "w", encoding="utf-8") as f:
                f.write(page)
        try:
            rec = parse_detail(page, rcl)
        except Exception as e:
            failed += 1
            fails.append(rcl)
            print(f"[recall] {rcl} 読み取り失敗 {e}", file=sys.stderr)
            continue
        if rec is None:
            missing += 1
            data.setdefault("not_found", []).append(rcl)
            continue
        rec["fetched"] = today
        data["recalls"].append(rec)
        added += 1
    if fails:
        data["failed_list"] = sorted(set(fails), reverse=True)
    else:
        data.pop("failed_list", None)
    if added or missing or fails or "failed_list" in data:
        data["updated"] = today
        save(args.out, data)
    print(f"[recall] 取得 {pages} ページ 追加 {added} 無い番号 {missing} 失敗 {failed}（次回に回す {len(fails)}）"
          f" 合計 {len(data['recalls'])}")
    return 0


# ---------------------------------------------------------------- 特集ページとの照らし合わせ（取り込まない）

FEATURE = "00000034421"  # 消費者庁の特集「モバイルバッテリー」
FEATURE_IGNORE = "00000008211"  # 特集にあるが入れないもの（ソニー NP-F750/F550。ビデオカメラ用の電池）
# 特集の本文（Quill の JSON を JS の文字列に入れたもの）のリンク：{"attributes":{"link":"…detail.php?rcl=N…"},"insert":"件名"}
FEATURE_LINK = re.compile(r'detail\.php\?rcl=(\d{1,11})[^"\\]*\\*"\},\\*"insert\\*":\\*"(.*?)\\*"\}')


def feature_links(page: str, self_rcl: str = "") -> list[tuple[str, str]]:
    """特集ページ → [(管理番号, 件名)]（重複なし・出てきた順。特集自身の番号は除く）"""
    seen, out = {self_rcl}, []
    for n, title in FEATURE_LINK.findall(page):
        rcl = n.zfill(11)
        if rcl not in seen:
            seen.add(rcl)
            out.append((rcl, html.unescape(title.replace("\\/", "/")).strip()))
    return out


def run_feature(args) -> int:
    """特集ページを 1 ページ取り、リンク先のうち recalls.json に無い番号を出す。何も書き換えない。
    無い番号があっても終了コードは 0（ワークフローを止めない）。取り込むかは人が詳細ページを見て決める"""
    data = load(args.out)
    known = {r["rcl"] for r in data["recalls"]}
    rcl = args.rcl.zfill(11)
    timeout = min(args.timeout, args.max_seconds) if args.max_seconds else args.timeout
    st, page = fetch(DETAIL.format(rcl=rcl), timeout)
    links = feature_links(page, rcl) if st == 200 else []
    if not links:
        print(f"[recall] 特集 {rcl} のリンクが読めない（{st} {page[:80] if st == 0 else ''}）", file=sys.stderr)
        return 0
    if args.save_html:
        os.makedirs(args.save_html, exist_ok=True)
        with open(os.path.join(args.save_html, rcl + ".html"), "w", encoding="utf-8") as f:
            f.write(page)
    ignore = {x.strip().zfill(11) for x in args.ignore.split(",") if x.strip()}
    nf = set(data.get("not_found", []))
    miss = [(n, t) for n, t in links if n not in known and n not in ignore]
    print(f"[recall] 特集 {rcl}：リンク {len(links)} 件・recalls.json に無いもの {len(miss)} 件"
          f"（除外 {len(ignore & {n for n, _ in links})} 件）")
    for n, t in miss:
        print(f"  {n}{'（無い番号と記録済み）' if n in nf else ''} {t}  {DETAIL.format(rcl=n)}")
    return 0


# ---------------------------------------------------------------- カタログとの照合（数えるだけ）

def catalog_jans(root: str = ROOT) -> dict[str, str]:
    """catalogs/*.json にある 13 桁・8 桁の数字（JAN）→ カタログのファイル名。"""
    out: dict[str, str] = {}

    def walk(o, fname):
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, str) and k.lower() in ("jan", "code", "jan_code") and re.fullmatch(r"\d{8}|\d{13}", v):
                    out.setdefault(v, fname)
                walk(v, fname)
        elif isinstance(o, list):
            for v in o:
                walk(v, fname)

    for p in sorted(glob.glob(os.path.join(root, "catalogs", "*.json"))):
        try:
            with open(p, encoding="utf-8-sig") as f:
                walk(json.load(f), os.path.basename(p))
        except Exception as e:
            print(f"[recall] {p} が読めない {e}", file=sys.stderr)
    return out


def match_catalog(recalls: list[dict], jans: dict[str, str]) -> list[tuple[str, str, str]]:
    """(管理番号, JAN, カタログ) の一致の一覧。"""
    return [(r["rcl"], j, jans[j]) for r in recalls for j in r.get("jan", []) if j in jans]


def run_match(args) -> int:
    data = load(args.recalls)
    jans = catalog_jans()
    hits = match_catalog(data["recalls"], jans)
    with_jan = sum(1 for r in data["recalls"] if r.get("jan"))
    print(f"[recall] リコール {len(data['recalls'])} 件（JAN あり {with_jan}）・カタログ JAN {len(jans)} → 一致 {len(hits)}")
    for h in hits:
        print("  ", *h)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd")
    mp = sub.add_parser("match")
    mp.add_argument("--recalls", default=DEFAULT_OUT)
    lp = sub.add_parser("list", help="区分の一覧から件名が合う番号を拾って取る")
    lp.add_argument("--category", default="2", help="区分の番号（2 = 家電製品）")
    lp.add_argument("--pages", type=int, default=2, help="一覧を何ページ（60 件ずつ）まで見るか")
    lp.add_argument("--start-page", type=int, default=0, help="一覧の何ページ目（0 始まり）から見るか（続きのページだけ見るとき）")
    lp.add_argument("--match", default=MOBILE_BATTERY, help="件名に合わせる正規表現（既定はモバイルバッテリー）")
    lp.add_argument("--min-rcl", type=int, default=31300, help="この管理番号より古いものは取らない")
    lp.add_argument("--max-fetch", type=int, default=40, help="詳細ページを取る件数の上限（残りは次回）")
    lp.add_argument("--max-seconds", type=float, default=0, help="この秒数を過ぎたら次の詳細ページを取らず、残りは次回（failed_list）。一覧の取得も含めて数える。0 は無制限")
    fp = sub.add_parser("feature", help="特集ページのリンク先のうち recalls.json に無い番号を出す（取り込まない）")
    fp.add_argument("--rcl", default=FEATURE, help="特集の管理番号（既定は特集「モバイルバッテリー」）")
    fp.add_argument("--ignore", default=FEATURE_IGNORE, help="無くても出さない番号（カンマ区切り。確かめて入れないと決めたもの）")
    fp.add_argument("--max-seconds", type=float, default=0, help="取得の時間の上限（秒。--timeout より短ければこちらを使う）。0 は無制限")
    for p in (lp, fp):
        p.add_argument("--interval", type=float, default=5)
        p.add_argument("--timeout", type=float, default=60)
        p.add_argument("--out", default=DEFAULT_OUT)
        p.add_argument("--save-html", default="")
    ap.add_argument("--limit", type=int, default=100, help="新しい番号を取る件数の上限")
    ap.add_argument("--past-limit", type=int, default=20, help="過去の番号を新しい順に取る件数の上限（1 回あたり）")
    ap.add_argument("--interval", type=float, default=3.5)
    ap.add_argument("--timeout", type=float, default=60)
    ap.add_argument("--max-seconds", type=float, default=0, help="この秒数を過ぎたら次の番号を取らずに止める（0 は無制限）")
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--save-html", default="")
    args = ap.parse_args(argv)
    args.interval = max(3.0, args.interval)
    try:
        if args.cmd == "list":
            return run_list(args)
        if args.cmd == "feature":
            return run_feature(args)
        return run_match(args) if args.cmd == "match" else run(args)
    except SystemExit:
        raise
    except Exception as e:  # ほかの工程を止めない
        print(f"[recall] 予期しない失敗（前回の JSON のまま）: {type(e).__name__}: {e}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
