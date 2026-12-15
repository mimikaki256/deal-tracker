"""カタログ作りの補助（BACKLOG S3）。出すのは下書きと確認用の一覧だけで、公式の確認と目視は人（作業者）が行う。

  python scripts/catalog_tool.py candidates "<検索語>" [--pages 2] [--save raw.json]
      Yahoo!ショッピングのキーワード検索（1ページ 50 件・1 リクエスト）の結果を JAN ごとに集計する。
      出品数・店舗数・最安・いちばん多い商品名・数量の表記（「20本」「14g」など）の多い順を出す。
      既にカタログにある JAN には印を付ける。--save で生の結果を保存（あとで --load で読み直せる。API を使わない）

  python scripts/catalog_tool.py sample <カタログID> [--jans 20 | --only JAN,JAN,...] [--n 30] [--seed 1] [--save raw.json | --load raw.json]
      カタログの JAN を無作為に最大 --jans 件（--only なら指定した JAN だけ。追加した JAN の目視用）を Yahoo で取得し（1 JAN 1 リクエスト）、本番と同じ判定（match_offer・_sane）
      を当てる。採用分から無作為に --n 件（何パック・合計の数量つき）と、除外分から無作為に --n 件（除外の理由つき）
      を出す。読み取りルールの目視確認用。--load には `python run.py fetch --catalog <id> --save-raw raw.json` や
      exclude_check.py --save の保存（{カタログID: {JAN: 結果}} の形）も渡せる（fetch で除外した出品の目視に、取り直しが要らない）

  python scripts/catalog_tool.py official <カタログID または catalogs/xxx.json> <公式ページの URL か保存したファイル>...
      公式ページ（製品詳細・一覧）の本文から JAN（13 桁・チェックディジットが正しいもの）を探し、カタログの JAN ごとに
      「どのページに載っているか・JAN の前後の数量の表記・JAN の直前にいちばん近い『N<count_word>』がカタログの数量と同じか」
      の照合表の下書きを出す。カタログに無い JAN が公式ページにあれば、追加候補として別に出す。
      URL は 1 回に 12 件まで・2 秒間隔で取得（外部サイトに負担をかけない）。判定は下書きで、最後は人が公式ページを見て決める

Yahoo API は 2.2 秒間隔（429 のときは 65 秒待って 1 回だけやり直す）。リクエスト数は最後に表示する。
"""
import argparse
import collections
import json
import random
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dealtracker import capsules, yahoo  # noqa: E402
from dealtracker.common import env, load_config, load_env, today_str  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
QTY = re.compile(r"(\d+(?:\.\d+)?)(本|個|袋|枚|杯|錠|包|粒|食|缶|箱|P|G|KG|ML|L|M|CM|入)(?![A-Z])")
REQUESTS = 0


def _get(params: dict) -> list[dict]:
    """Yahoo に 1 回問い合わせる（間隔 2.2 秒）"""
    global REQUESTS
    REQUESTS += 1
    try:
        return yahoo._request(params).get("hits", [])
    finally:
        time.sleep(float(os.environ.get("PRICELOG_API_INTERVAL", "2.2")))


def _base() -> dict:
    appid = env("YAHOO_CLIENT_ID")
    if not appid:
        raise SystemExit("YAHOO_CLIENT_ID が未設定です（.env を確認）")
    return {"appid": appid, "in_stock": "true", "condition": "new", "image_size": 146}


def _clean(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", name or "")).strip()


def candidates(a) -> None:
    if a.load:
        hits = json.loads(Path(a.load).read_text(encoding="utf-8"))
    else:
        hits = []
        for page in range(1, a.pages + 1):
            got = _get({**_base(), "query": a.keyword, "results": 50, "start": (page - 1) * 50 + 1,
                        "sort": "-review_count"})
            hits += got
            if len(got) < 50:
                break
        if a.save:
            Path(a.save).write_text(json.dumps(hits, ensure_ascii=False), encoding="utf-8")
    known = {}
    for cat in capsules.load_catalogs(load_config()):
        for fl in cat["items"]:
            for sku in fl["skus"]:
                known[sku["jan"]] = f"{cat['id']}:{fl['id']}"
    by = collections.defaultdict(list)
    for h in hits:
        by[h.get("janCode") or "(JANなし)"].append(h)
    print(f"# 「{a.keyword}」 {len(hits)} 件・JAN {len(by)} 種（出品数の多い順）")
    print("JAN\t出品\t店舗\t最安\t数量の表記（多い順）\t既存\t商品名の例")
    for jan, hs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        names = [_clean(h.get("name", "")) for h in hs]
        qty = collections.Counter()
        for n in names:
            qty.update({"".join(m) for m in QTY.findall(capsules._norm(n))})
        shops = {(h.get("seller") or {}).get("sellerId") for h in hs}
        low = min(int(h.get("price") or 0) for h in hs)
        top = " ".join(f"{k}×{v}" for k, v in qty.most_common(5))
        ex = min(names, key=len)[:80]
        print(f"{jan}\t{len(hs)}\t{len(shops)}\t{low}\t{top}\t{known.get(jan, '')}\t{ex}")


def sample(a) -> None:
    conf = load_config()
    cat = next((c for c in capsules.load_catalogs(conf) if c["id"] == a.catalog), None)
    if cat is None:
        raise SystemExit(f"カタログ {a.catalog} が見つからない（catalogs/*.json の id・enabled を確認）")
    pairs = [(fl, sku) for fl in cat["items"] for sku in fl["skus"]]
    rnd = random.Random(a.seed)
    if a.only:
        want = [j.strip() for j in a.only.split(",") if j.strip()]
        known = {sku["jan"] for _, sku in pairs}
        missing = [j for j in want if j not in known]
        if missing:
            raise SystemExit(f"カタログ {a.catalog} に無い JAN：{', '.join(missing)}")
        pairs = [(fl, sku) for fl, sku in pairs if sku["jan"] in set(want)]
    if a.load:
        raw = json.loads(Path(a.load).read_text(encoding="utf-8"))
        if isinstance(raw.get(a.catalog), dict):  # run.py fetch --save-raw・exclude_check.py --save の形（{カタログID: {JAN: 結果}}）
            raw = raw[a.catalog]
    else:
        raw = {}
        picked = pairs if a.only else rnd.sample(pairs, min(a.jans, len(pairs)))
        for fl, sku in picked:
            raw[sku["jan"]] = _get({**_base(), "jan_code": sku["jan"], "results": 50, "sort": "+price"})
        if a.save:
            Path(a.save).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    today = today_str()
    ok, ng = [], []
    for fl, sku in pairs:
        if sku["jan"] not in raw:
            continue
        found = {}
        for i, h in enumerate(raw[sku["jan"]]):
            why = []
            o = capsules.match_offer(cat, fl, sku, h, today, why)
            if o and capsules.from_sets(i, o):
                continue
            if o:
                found[o["offer_code"]] = o
            else:
                ng.append((fl["name"], sku, why[0] if why else "?", _clean(h.get("name", ""))))
        kept = capsules._sane(list(found.values()), sku["units"])
        codes = {o["offer_code"] for o in kept}
        for o in found.values():
            if o["offer_code"] in codes:
                ok.append((fl["name"], sku, o))
            else:
                ng.append((fl["name"], sku, "1パックあたりが中央値から外れる", o["name"]))
    print(f"# {cat['id']}：JAN {len(raw)} 件を判定。採用 {len(ok)} 件・除外 {len(ng)} 件")
    print(f"\n## 採用（無作為 {min(a.n, len(ok))} 件）：商品 / JAN（1{cat['pack_word']}の数量） → 何パック・合計 / 価格 / 商品名")
    for name, sku, o in rnd.sample(ok, min(a.n, len(ok))):
        print(f"- {name} / {sku['jan']}（{sku['count']}{cat['count_word']}） → {o['boxes']}{cat['pack_word']}・"
              f"{o['cups']}{cat['unit']} / {o['price']}円 / {o['name'][:90]}")
    print(f"\n## 除外（無作為 {min(a.n, len(ng))} 件）：商品 / JAN / 理由 / 商品名")
    for name, sku, why, n in rnd.sample(ng, min(a.n, len(ng))):
        print(f"- {name} / {sku['jan']} / {why} / {n[:90]}")
    print("\n## 除外の理由の内訳")
    for why, c in collections.Counter(w for _, _, w, _ in ng).most_common():
        print(f"- {why}：{c} 件")


JAN = re.compile(r"(?<!\d)(4[59]\d{11})(?!\d)")
MAX_URLS = 12


def jan_ok(j: str) -> bool:
    """JAN（EAN-13）のチェックディジットが正しいか"""
    d = [int(c) for c in j]
    return (10 - sum(x * (3 if i % 2 else 1) for i, x in enumerate(d[:12])) % 10) % 10 == d[12]


def _page_text(src: str) -> tuple[str, str]:
    """公式ページ（URL か保存した HTML・テキスト）を、タイトルと本文のテキスト（NFKC で正規化）にする"""
    if re.match(r"https?://", src):
        import urllib.parse
        import urllib.request
        url = urllib.parse.quote(src, safe=":/?&=%#+~;,@!$'()*")  # 日本語を含む URL もそのまま渡せるように
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; pricelog-catalog-tool)"})
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read(3_000_000)
            cs = r.headers.get_content_charset()
        time.sleep(2)
    else:
        raw, cs = Path(src).read_bytes(), None
    if not cs:
        # <script charset="UTF-8"> などに惑わされないよう、<meta> の charset だけを見る
        m = re.search(rb"<meta[^>]*charset=[\"']?([\w-]+)", raw[:6000], re.I)
        cs = m.group(1).decode() if m else "utf-8"
    cs = cs.lower()
    if cs in ("shift_jis", "shift-jis", "sjis", "x-sjis", "windows-31j", "ms932"):
        cs = "cp932"  # Shift_JIS 表記のページも機種依存文字（①など）を含むことが多い
    html = None
    for c in dict.fromkeys((cs, "utf-8", "cp932")):  # 宣言どおりに読めなければ、ほかの候補を試す
        try:
            html = raw.decode(c)
            break
        except (UnicodeDecodeError, LookupError):
            pass
    if html is None:
        html = raw.decode("utf-8", errors="replace")
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    import html as _h
    title = _clean(_h.unescape(m.group(1))).rstrip(" <") if m else ""
    html = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.I | re.S)
    text = _clean(re.sub(r"<br\s*/?>|</(p|div|tr|td|th|li|dd|dt)>", " ", html, flags=re.I))
    text = unicodedata.normalize("NFKC", _h.unescape(text))
    # 「45-14603-24471-7」のようにハイフンで区切った JAN（アサヒ飲料など）を 13 桁につなぐ
    text = re.sub(r"(?<![\d-])(\d{2})-(\d{5})-(\d{5})-(\d)(?![\d-])", r"\1\2\3\4", text)
    return title, text


def official(a) -> None:
    if a.catalog.endswith(".json"):
        cat = json.loads(Path(a.catalog).read_text(encoding="utf-8"))
    else:
        cat = next((c for c in capsules.load_catalogs(load_config()) if c["id"] == a.catalog), None)
        if cat is None:
            raise SystemExit(f"カタログ {a.catalog} が見つからない（catalogs/*.json の id・enabled を確認）")
    urls = [s for s in a.sources if re.match(r"https?://", s)]
    if len(urls) > MAX_URLS:
        raise SystemExit(f"URL は 1 回に {MAX_URLS} 件まで（今 {len(urls)} 件）。ページを保存してファイルで渡すか、分けて実行する")
    found = collections.defaultdict(list)  # JAN → [(ページ番号, 前後の文)]
    pages = []
    for src in a.sources:
        try:
            title, text = _page_text(src)
        except Exception as e:  # noqa: BLE001  取れなかったページは表に出して続ける
            pages.append((src, f"（取得できない：{e}）", 0))
            continue
        n, prev = 0, 0
        for m in JAN.finditer(text):
            if not jan_ok(m.group(1)):
                continue
            n += 1
            # 前後の文は、ひとつ前の JAN の後ろから（一覧ページで隣の商品の数量を拾わないため）。後ろは数量の集計にだけ使う
            nxt = JAN.search(text, m.end())
            end = min(m.end() + a.width // 2, nxt.start() if nxt else len(text))
            found[m.group(1)].append((len(pages) + 1, text[max(prev, m.start() - a.width):m.start()],
                                      text[m.end():end]))
            prev = m.end()
        pages.append((src, title[:60], n))
    print(f"# 公式の照合表（下書き）：{cat['id']}　ページ {len(pages)} 件")
    for i, (src, title, n) in enumerate(pages, 1):
        print(f"- p{i}：{title}（JAN {n} 件）{src}")
    cw = cat.get("count_word", "")
    print(f"\n## カタログの JAN（判定は下書き。「一致の候補」も公式ページを開いて目で確かめる）")
    print("商品 / JAN / カタログの数量 / 載っているページ / 前後の数量の表記（多い順） / 下書きの判定")
    known = set()
    tally = collections.Counter()
    for fl in cat["items"]:
        for sku in fl["skus"]:
            known.add(sku["jan"])
            hits = found.get(sku["jan"], [])
            want = f"{sku['count']}{cw}"
            qty = collections.Counter()
            near = set()  # JAN の直前にいちばん近い「N<count_word>」の N
            for _, before, after in hits:
                qty.update({"".join(m) for m in QTY.findall(capsules._norm(before + " " + after))})
                ns = re.findall(rf"(?<![\d.])(\d+)\s*{re.escape(cw)}", before) if cw else []
                if ns:
                    near.add(int(ns[-1]))
            if not hits:
                verdict = "公式ページに無い"
            elif near == {sku["count"]}:
                verdict = "一致の候補"
            elif near:
                verdict = f"要確認（直前の表記は {'・'.join(f'{x}{cw}' for x in sorted(near))}）"
            else:
                verdict = "要確認（数量が前に無い）"
            tally[verdict.split("（")[0] if verdict.startswith("要確認") else verdict] += 1
            where = ",".join(sorted({f"p{p}" for p, _, _ in hits})) or "-"
            top = " ".join(f"{k}×{v}" for k, v in qty.most_common(4)) or "-"
            mark = "" if sku.get("official", True) else "（official=false）"
            print(f"- {fl['name']} / {sku['jan']}{mark} / {want} / {where} / {top} / {verdict}")
    print("\n## 判定の内訳")
    for k, v in tally.most_common():
        print(f"- {k}：{v} 件")
    extra = {j: h for j, h in found.items() if j not in known}
    print(f"\n## 公式ページにあってカタログに無い JAN（追加の候補）：{len(extra)} 件")
    for j, hs in sorted(extra.items()):
        p, before, after = hs[0]
        print(f"- {j} / p{p} / …{before[-70:]}［JAN］{after[:30]}…")


def main() -> None:
    load_env()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("candidates")
    c.add_argument("keyword")
    c.add_argument("--pages", type=int, default=1)
    s = sub.add_parser("sample")
    s.add_argument("catalog")
    s.add_argument("--jans", type=int, default=20)
    s.add_argument("--only", help="取得する JAN をカンマ区切りで指定（無作為に選ばない。最大 40 件）")
    s.add_argument("--n", type=int, default=30)
    s.add_argument("--seed", type=int, default=1)
    o = sub.add_parser("official")
    o.add_argument("catalog")
    o.add_argument("sources", nargs="+")
    o.add_argument("--width", type=int, default=80, help="JAN の前の何文字を数量の表記の検索に使うか（後ろはその半分）")
    for x in (c, s):
        x.add_argument("--save")
        x.add_argument("--load")
    a = p.parse_args()
    if a.cmd == "official":
        official(a)
        return
    if a.cmd == "candidates":
        a.pages = max(1, min(a.pages, 4))  # 1回の作業で Yahoo API を使いすぎない（作業全体で 80 リクエスト程度まで）
    else:
        a.jans = max(1, min(a.jans, 40))
        if a.only and len([j for j in a.only.split(",") if j.strip()]) > 40:
            raise SystemExit("--only は 40 件まで（1回の作業で Yahoo API を使いすぎない）")
    (candidates if a.cmd == "candidates" else sample)(a)
    if REQUESTS:
        print(f"\n（Yahoo API：{REQUESTS} リクエスト）")


if __name__ == "__main__":
    main()
