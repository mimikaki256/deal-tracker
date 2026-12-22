"""数量が読めずに比較から外れた出品の、カタログごとの件数と代表の名前（多い順）。API は使わない。

  python scripts/miss_report.py [カタログID,...] [--db data/prices.db] [--top 30] [--names 3] [--kind pack|qty|loose|all] [--still]

run.py fetch が JAN ごとに最新の取得分を cap_miss に残したもの（dealtracker/capsules.py の misses）を読む。
  pack＝まとめ売りで、1パックの数量が商品名に無い／qty＝セット数が範囲外か、数量の表記が合わない／loose＝合計の本数が読めない
  除外語・そのほかの理由で外れたものは件数だけ。まだ取り直していない JAN は数に入らない（「記録 n/全 JAN」で見る）
  --still：記録した名前を今のカタログ・capsules.py で判定し直し、「まだ外れる」件数で並べる。名前の頭に
  まだ外れるものは [kind] と今の理由、今のルールなら採れるものは [採用] と読み取り（セット数x合計）を出す
  （記録した日の日付で判定するので、変わるのはルールの分だけ。cap_miss に残るのは JAN ごとに最大数件の名前）
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dealtracker import capsules  # noqa: E402
from dealtracker.common import DATA_DIR, load_config  # noqa: E402

KINDS = ("pack", "qty", "loose")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("catalogs", nargs="?", default="")
    p.add_argument("--db", default=str(DATA_DIR / "prices.db"))
    p.add_argument("--top", type=int, default=30)
    p.add_argument("--names", type=int, default=3)
    p.add_argument("--kind", choices=(*KINDS, "all"), default="all")
    p.add_argument("--still", action="store_true", help="記録した名前を今のルールで判定し直す")
    a = p.parse_args()
    kinds = KINDS if a.kind == "all" else (a.kind,)
    only = {c for c in a.catalogs.split(",") if c}
    con = sqlite3.connect(Path(a.db).resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='cap_miss'").fetchone():
        raise SystemExit("cap_miss がまだありません（この版で価格を取得すると作られます）")
    rec = {(r["catalog"], r["jan"]): r for r in con.execute("SELECT * FROM cap_miss")}
    hits = {(r["catalog"], r["jan"]): r["hits"] or 0 for r in con.execute("SELECT catalog, jan, hits FROM cap_fetch")}
    if a.still:
        return still(con, rec, kinds, only, a)
    out = []
    for cat in capsules.load_catalogs(load_config()):
        if only and cat["id"] not in only:
            continue
        jans = {sku["jan"]: fl["name"] for fl in cat["items"] for sku in fl["skus"]}
        rows = [rec[cat["id"], j] for j in jans if (cat["id"], j) in rec]
        if rows:
            out.append((sum(r[k] for r in rows for k in kinds), cat["id"], jans, rows))
    out.sort(key=lambda x: (-x[0], x[1]))
    print(f"記録のあるカタログ {len(out)}・JAN {sum(len(x[3]) for x in out)}・数量が読めず外れた出品 {sum(x[0] for x in out)} 件"
          + (f"（{a.kind} だけ）" if a.kind != "all" else ""))
    for n, cid, jans, rows in out[:a.top]:
        c = {k: sum(r[k] for r in rows) for k in (*KINDS, "excluded", "other")}
        print(f"\n# {cid}：{n} 件（pack {c['pack']}・qty {c['qty']}・loose {c['loose']}）／取得 "
              f"{sum(hits.get((cid, r['jan']), 0) for r in rows)} 件・除外語 {c['excluded']}・そのほか {c['other']}"
              f"／記録 {len(rows)}/{len(jans)} JAN")
        left = a.names
        for r in sorted(rows, key=lambda r: -sum(r[k] for k in kinds)):  # 外れた件数の多い JAN から
            for kind, price, name in json.loads(r["names"] or "[]"):
                if left and kind in kinds:
                    left -= 1
                    print(f"  - [{kind}] {r['jan']} {jans[r['jan']]}｜{price:,}円｜{name}")


def rejudge(cat: dict, jan: str, name: str, price: int, today: str) -> tuple[str, str]:
    """記録した名前 1 件を今のルールで判定する。("ok", "セット数x合計") か ("ng", 理由)"""
    why: list = []
    for fl in cat["items"]:
        for sku in fl["skus"]:
            if sku["jan"] == jan:
                o = capsules.match_offer(cat, fl, sku, {"name": name, "janCode": jan, "price": price}, today, why)
                if o:
                    return "ok", f"{o['boxes']}x={o['cups']:g}{cat.get('unit', '')}"
    return "ng", why[0] if why else "JAN が今のカタログに無い"


def still(con, rec: dict, kinds: tuple, only: set, a) -> None:
    """--still：記録した名前を今のルールで判定し直し、まだ外れる件数の多い順に出す"""
    out = []
    for cat in capsules.load_catalogs(load_config()):
        if only and cat["id"] not in only:
            continue
        jans = {sku["jan"]: fl["name"] for fl in cat["items"] for sku in fl["skus"]}
        res = []  # (まだ外れるか, kind, JAN, 価格, 名前, 理由か読み取り)
        for j in jans:
            r = rec.get((cat["id"], j))
            for kind, price, name in json.loads(r["names"] or "[]") if r else []:
                if kind in kinds:
                    st, info = rejudge(cat, j, name, price, (r["ts"] or "")[:10] or None)
                    res.append((st == "ng", kind, j, price, name, info))
        if res:
            out.append((sum(x[0] for x in res), len(res), cat["id"], jans, res))
    out.sort(key=lambda x: (-x[0], x[2]))
    print(f"記録した名前 {sum(x[1] for x in out)} 件のうち、今のルールでまだ外れる {sum(x[0] for x in out)} 件"
          f"（{len(out)} カタログ）" + (f"（{a.kind} だけ）" if a.kind != "all" else ""))
    for n, total, cid, jans, res in out[:a.top]:
        print(f"\n# {cid}：まだ外れる {n}/{total} 件")
        left = a.names
        for ng, kind, j, price, name, info in sorted(res, key=lambda x: not x[0]):
            if left:
                left -= 1
                print(f"  - [{kind if ng else '採用'}] {j} {jans[j]}｜{price:,}円｜{name}｜{info}")


if __name__ == "__main__":
    main()
