"""価格 DB の健全性チェック（ワークフロー用）。

  python scripts/dbcheck.py count  <db> <out.json>   # 行数を記録
  python scripts/dbcheck.py verify <db> <before.json> # 壊れていない・行数が減っていないことを確認

verify が失敗したら終了コード 1（GitHub Releases へのアップロードを止める）。
価格 DB は追記・更新のみで行を消さないため、どの表も行数は減らない前提。
"""
import json
import sqlite3
import sys

TABLES = ("items", "daily", "deals", "cap_offers", "cap_daily", "cap_fetch")


def counts(path: str) -> dict:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        ok = con.execute("PRAGMA integrity_check").fetchone()[0]
        if ok != "ok":
            raise SystemExit(f"integrity_check: {ok}")
        names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES if t in names}
    finally:
        con.close()


def main() -> None:
    mode, db, ref = sys.argv[1:4]
    now = counts(db)
    if mode == "count":
        with open(ref, "w", encoding="utf-8") as f:
            json.dump(now, f)
        print("rows:", now)
        return
    with open(ref, encoding="utf-8") as f:
        before = json.load(f)
    print("before:", before)
    print("after: ", now)
    bad = [t for t, n in before.items() if now.get(t, 0) < n]
    if bad:
        raise SystemExit(f"rows decreased: {bad}")
    if now.get("items", 0) == 0:
        raise SystemExit("items is empty")
    print("ok")


if __name__ == "__main__":
    main()
