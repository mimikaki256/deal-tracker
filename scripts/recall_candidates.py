"""リコールとガジェットの商品の「候補」を出す（BACKLOG 0recall 段階 3。表示はしない）。

ガジェット（DB の items）は JAN が無いので、data/recalls.json の型番・事業者名と商品名を比べる。
  - 型番：英字と数字の両方を含む 3 字以上の塊（ハイフン区切りを含む）。比べるときは大文字にしてハイフン・空白・
    かっこ（色の記号など）を除く。容量・出力などの単位（10000mAh・22.5W・PD20W・USB3.0 など）は型番とみなさない。
  - ブランド：リコールの題名の「」の前（事業者名）と、題名・商品名の中の英字の語（3 字以上）。商品名か店名に含まれれば一致。
型番とブランドの両方が一致したものを「候補」、型番だけ一致したものを「型番のみ（誤一致の可能性が高い）」として出す。
候補は人が公式の案内（recalls.json の url）で確かめ、確かめたものだけを手で設定に書く。このスクリプトは何も書き換えない。

使い方: python scripts/recall_candidates.py [--db data/prices.db] [--recalls data/recalls.json] [--json]
"""
import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKEN = re.compile(r"[A-Za-z0-9]+(?:[-‐－][A-Za-z0-9]+)*")
# 型番ではない単位つきの数・規格名
UNIT = re.compile(r"^(?:\d+(?:\.\d+)?(?:MAH|WH|W|A|V|GB|TB|MB|MM|CM|M|G|KG|K|P|HZ|MBPS|GBPS|IN1|PCS|SET)"
                  r"|\d+(?:ML|L|RPM|INCH|SP)|\d+G?X\d+|CLASS\d+|GEN\d+X\d+|WINDOWS\d+|SWITCH\d*|TYPE\d+|HDD\d+TB|\d+PRO|PD\d+W?|QC\d+(?:\.\d+)?|USB\d+(?:\.\d+)?(?:GEN\d+)?|GEN\d+|TYPE[AC]?|UHS\d*|U\d|V\d+|A\d|C\d+|"
                  r"QI\d*|IPHONE\d*\w*|IPAD\w*|GALAXY\w*|PIXEL\w*|NVME\w*|PCIE\d*\w*|SATA\d*\w*|M2|DDR\d|LED\d*|X\d+|\d+X|"
                  r"(?:19|20)\d\d\w*|\d+)$")
NORM = re.compile(r"[-‐－\s]|\([^)]*\)|（[^）]*）")
BRAND_STOP = {"USB", "TYPE", "LED", "SKU", "THE", "AND", "PD", "SET", "NEW", "PRO", "MAX", "MINI", "SLIM", "CABLE", "POWER", "BANK", "BATTERY", "MAGSAFE"}


def norm(code):
    return NORM.sub("", code).upper()


def model_tokens(text):
    out = set()
    for t in TOKEN.findall(re.sub(r"https?://\S+", " ", text or "")):
        n = norm(t)
        if len(n) < 3 or not re.search(r"[A-Z]", n) or not re.search(r"\d", n) or UNIT.match(n):
            continue
        out.add(n)
    return out


def recall_models(r):
    codes = set()
    for c in (r.get("model_codes") or []):
        n = norm(c)
        if len(n) >= 3 and re.search(r"[A-Z]", n) and re.search(r"\d", n):
            codes.add(n)
    # model_codes が空のときは題名・型番欄から拾う
    if not codes:
        codes = model_tokens(" ".join([r.get("title", ""), " ".join(r.get("models") or [])]))
    return codes


def recall_brands(r):
    title = r.get("title", "")
    brands = set()
    m = re.match(r"\s*([^「]+?)「", title)
    if m:
        brands.add(m.group(1).strip().lower())
    for w in re.findall(r"[A-Za-z][A-Za-z&'.]{2,}", title + " " + (r.get("product") or "")):
        if w.upper() not in BRAND_STOP:
            brands.add(w.lower())
    return {b for b in brands if len(b) >= 2}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "data" / "prices.db"))
    ap.add_argument("--recalls", default=str(ROOT / "data" / "recalls.json"))
    ap.add_argument("--json", action="store_true", help="結果を JSON で出す")
    a = ap.parse_args()
    recalls = json.loads(Path(a.recalls).read_text(encoding="utf-8"))["recalls"]
    con = sqlite3.connect(a.db)
    items = con.execute("SELECT item_code, category, name, shop, url FROM items").fetchall()
    item_tok = [(it, model_tokens(it[2])) for it in items]
    cands, model_only = [], []
    n_rc = 0
    for r in recalls:
        codes = recall_models(r)
        if not codes:
            continue
        n_rc += 1
        brands = recall_brands(r)
        for (code, cat, name, shop, url), toks in item_tok:
            hit = sorted(codes & toks)
            if not hit:
                continue
            text = f"{name} {shop}".lower()
            bh = sorted(b for b in brands if b in text)
            row = {"rcl": r["rcl"], "recall": r["title"], "recall_url": r.get("url", ""), "start_date": r.get("start_date", ""),
                   "models": hit, "brands": bh, "item_code": code, "category": cat, "name": name, "shop": shop, "url": url}
            (cands if bh else model_only).append(row)
    if a.json:
        json.dump({"candidates": cands, "model_only": model_only}, sys.stdout, ensure_ascii=False, indent=1)
        return
    print(f"リコール {len(recalls)} 件（型番の分かるもの {n_rc} 件）× ガジェット {len(items)} 件")
    print(f"候補（型番とブランドが一致）: {len(cands)} 件")
    for c in cands:
        print(f"  [{c['rcl']}] {c['recall']}\n     型番 {','.join(c['models'])} ブランド {','.join(c['brands'])} → {c['item_code']}（{c['category']}）{c['name'][:70]}／{c['shop']}")
    print(f"型番のみ一致（ブランド不一致。誤一致の可能性が高い）: {len(model_only)} 件")
    for c in model_only:
        print(f"  [{c['rcl']}] {c['recall'][:50]}\n     型番 {','.join(c['models'])} → {c['item_code']}（{c['category']}）{c['name'][:70]}／{c['shop']}")


if __name__ == "__main__":
    main()
