"""
使い方:
  python run.py all            取得 → 値下がり検知 → X投稿 → ブログ生成（本番）
  python run.py all --dummy    ダミーデータで一通り動かす（APIキー不要）
  python run.py fetch          取得と検知のみ
  python run.py fetch --catalog <id>[,<id>...]
                               確認用：catalogs/*.json のうち指定したカタログだけを取得（全 JAN。既存カテゴリと他のカタログは取りにいかない）
  python run.py build          ブログ生成のみ
  python run.py build --db <path> --today latest
                               確認用：別の DB（例：リリースの DB のコピー）で、DB にある最新の日付を「今日」として生成
                               （最新 DB は gh release download data --repo mimikaki256/deal-tracker --pattern prices.db --dir <dir>）
X への実投稿は環境変数 X_POST_ENABLED=1 のときだけ。それ以外は data/x_posts.log に出力。
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

from dealtracker import db as dbm
from dealtracker import deals as dealsm
from dealtracker import bsky, site, xpost
from dealtracker.common import DATA_DIR, load_config, load_env, now_jst, today_str

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)  # 1行ずつ出す（Actions のログの時刻を、実際の時刻にする）


def do_fetch(con, conf, dummy: bool, ts: str, today: str, only_catalogs: list[str] | None = None,
             save_raw: str | None = None) -> set[str]:
    if only_catalogs:  # 確認用：指定したカタログだけ（既存カテゴリの検索はしない）
        return _fetch_catalogs(con, conf, ts, today, only_catalogs, save_raw)
    if dummy:
        from dealtracker.dummy import seed
        if con.execute("SELECT COUNT(*) FROM daily").fetchone()[0] == 0:
            print("ダミー履歴を生成中…")
        observed = seed(con, today)
    else:
        from dealtracker import rakuten, yahoo
        from dealtracker.common import env
        sources = [
            ("rakuten", "RAKUTEN_APP_ID", rakuten.fetch_category, conf["rakuten"]),
            ("yahoo", "YAHOO_CLIENT_ID", yahoo.fetch_category, conf.get("yahoo", conf["rakuten"])),
        ]
        observed = []
        for name, key, fetch, sconf in sources:
            if name not in conf.get("sources", ["rakuten"]):
                continue
            if not env(key):
                print(f"[{name}] {key} が未設定のためスキップ")
                continue
            for cat in conf["categories"]:
                print(f"[{name}/{cat['name']}] 取得中…")
                observed += fetch(cat, sconf)
        from dealtracker.quality import filter_suspicious
        observed = filter_suspicious(observed, conf)
        if not observed:
            raise SystemExit("取得できた商品が0件です。.env のID設定を確認してください。")
    for item in observed:
        dbm.upsert_observation(con, item, ts, today)
    con.commit()
    print(f"取得: {len(observed)}商品")
    if not dummy:
        import time
        from dealtracker import capsules, yahoo
        yahoo.STATS["before_catalogs"] = yahoo.STATS["limited"]  # ガジェットの取得で出た 429 では、カタログの間隔を広げない
        capsules.pace_reset()
        cats = capsules.load_catalogs(conf)
        fc = conf.get("catalog_fetch", {})
        only = capsules.plan(con, cats, ts, fc.get("max_per_run", 200), fc.get("min_interval_hours", 0))
        total_jans = sum(len(fl["skus"]) for cg in cats for fl in cg["items"])
        print(f"[catalog] 今回の取得対象: {len(only)}/{total_jans} JAN")
        print(f"[catalog] 取得前の遅れ: {capsules.freshness(con, cats, ts)}")
        deadline = time.monotonic() + fc.get("max_minutes", 9) * 60
        for cg in capsules.order(con, cats, only):  # catalogs/*.json（ドルチェ グストなど、JAN で固定した比較）
            print(f"[catalog:{cg['id']}] 取得中…")
            try:
                n = capsules.fetch(con, ts, today, catalogs=[cg], only=only, deadline=deadline)
                print(f"[catalog:{cg['id']}] 取得: {n}出品")
            except Exception as ex:  # カタログの失敗で、既存カテゴリや他のカタログの更新を止めない
                print(f"[catalog:{cg['id']}] エラー: {ex}")
        # 429 のやり直しでも取れなかった JAN を、時間が残っていればその回の最後に 1 回だけ取り直す（残らなければ次の回の plan が先に拾う）
        failed = set(capsules.FETCH_STATS["limited_jans"])
        again = 0
        if failed and time.monotonic() < deadline:
            print(f"[catalog] 429 で取れなかった {len(failed)} JAN を取り直す")
            for cg in [c for c in cats if any(k[0] == c["id"] for k in failed)]:
                try:
                    capsules.fetch(con, ts, today, catalogs=[cg], only=failed, deadline=deadline)
                except Exception as ex:
                    print(f"[catalog:{cg['id']}] エラー: {ex}")
            again = sum(1 for c, j in failed if con.execute("SELECT 1 FROM cap_fetch WHERE catalog=? AND jan=? AND last_ok=?",
                                                            (c, j, ts)).fetchone())
        done = con.execute("SELECT COUNT(*) FROM cap_fetch WHERE last_ok=?", (ts,)).fetchone()[0]
        # 取れなかった数の内訳。429 は _request が 65 秒待ってやり直すので、ほとんどは取れて「429 で取れなかった」は 0 になる。
        # 取れなかった分の多くは、その待ちで持ち時間を使い切って問い合わせなかった JAN（時間切れ）
        tried = sum(1 for c, j in only if con.execute("SELECT 1 FROM cap_fetch WHERE catalog=? AND jan=? AND last_try=?",
                                                      (c, j, ts)).fetchone())
        print(f"[catalog] Yahoo への問い合わせ: {yahoo.stats_text()}")
        fs = capsules.FETCH_STATS
        print(f"[catalog] まとめ売りの 2 回目: {fs['sets']} 回・省いた {fs['sets_skipped']} 回、"
              f"429 のやり直しでも取れなかった JAN: {len(failed)}（最後に取り直して取れた {again}）、間隔を戻した回数: {fs['slow_off']}")
        print(f"[catalog] 取得できた数: {done}/{len(only)} JAN（時間切れで問い合わせず次回に回した {len(only) - tried}）、取得後の遅れ: {capsules.freshness(con, cats, ts)}")
    return {i["item_code"] for i in observed}


def _fetch_catalogs(con, conf, ts: str, today: str, ids: list[str], save_raw: str | None = None) -> set[str]:
    import time
    from dealtracker import capsules
    cats = {cg["id"]: cg for cg in capsules.load_catalogs(conf)}
    unknown = [i for i in ids if i not in cats]
    if unknown:
        raise SystemExit(f"カタログが見つかりません: {', '.join(unknown)}（catalogs/*.json の id を指定）")
    fc = conf.get("catalog_fetch", {})
    deadline = time.monotonic() + fc.get("max_minutes", 9) * 60
    raw = {} if save_raw else None
    for i in ids:
        cg = cats[i]
        print(f"[catalog:{i}] 取得中…（{sum(len(fl['skus']) for fl in cg['items'])} JAN）")
        n = capsules.fetch(con, ts, today, catalogs=[cg], only=None, deadline=deadline, raw_out=raw)
        print(f"[catalog:{i}] 取得: {n}出品")
    if save_raw:  # 除外した出品の目視は scripts/catalog_tool.py sample <id> --load <このファイル> で（API を使わない）
        import json
        Path(save_raw).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        print(f"生の取得結果を保存: {save_raw}（catalog_tool.py sample <カタログID> --load で除外の理由を見られる）")
    return set()


def do_post(con, conf, found: list[dict], today: str) -> None:
    dc = conf["deals"]
    cats = {c["id"]: c for c in conf["categories"]}
    posted_today = con.execute("SELECT COUNT(*) FROM deals WHERE date=? AND posted>0", (today,)).fetchone()[0]
    budget = min(dc["max_posts_per_run"], dc["max_posts_per_day"] - posted_today)
    base = conf["site"].get("base_url", "").rstrip("/")
    for d in found[: max(budget, 0)]:
        item = con.execute("SELECT * FROM items WHERE item_code=?", (d["item_code"],)).fetchone()
        page_url = f"{base}/item/{site.slug(d['item_code'])}/" if base else ""
        text = xpost.compose(item, d, cats[item["category"]], conf, page_url)
        real, pid = False, "dry-run"
        try:
            real, pid = xpost.post(text)
        except RuntimeError as e:
            print(f"  ! X: {e}")
        if page_url:  # Bluesky はブログの商品ページURLを載せる（短くて、検索流入にもつながる）
            try:
                b_text = bsky.compose(item, d, cats[item["category"]], page_url)
                b_real, b_id = bsky.post(b_text)
                if b_real:
                    real, pid = True, b_id
            except RuntimeError as e:
                print(f"  ! Bluesky: {e}")
        con.execute(
            "UPDATE deals SET posted=?, post_text=?, post_id=? WHERE id=(SELECT MAX(id) FROM deals WHERE item_code=?)",
            (1 if real else 2, text, pid, d["item_code"]))
        print(f"  {'投稿' if real else 'ドライラン'}: {item['name'][:40]} {d['price']:,}円 (-{d['drop_pct']}%)")
    con.commit()
    if len(found) > budget:
        print(f"  （投稿上限のため {len(found) - max(budget, 0)} 件は投稿せずサイトのみ掲載）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["all", "fetch", "build"])
    ap.add_argument("--dummy", action="store_true", help="ダミーデータを使う（data/dummy.db）")
    ap.add_argument("--db", help="使う DB のパス（確認用。既定は data/prices.db）")
    ap.add_argument("--catalog", help="fetch のみ：取得するカタログの id（catalogs/*.json の id。カンマ区切りで複数可）。確認用")
    ap.add_argument("--today", help="build のみ：「今日」の日付 YYYY-MM-DD か latest（DB の最新の日付）。確認用")
    ap.add_argument("--save-raw", help="fetch --catalog のみ：Yahoo の生の取得結果を JSON に保存する（除外した出品の目視用。"
                                       "scripts/catalog_tool.py sample <id> --load で読み直す）")
    args = ap.parse_args()

    load_env()
    conf = load_config()
    now = now_jst()
    ts, today = now.isoformat(timespec="seconds"), today_str(now)
    con = dbm.connect(Path(args.db) if args.db else DATA_DIR / ("dummy.db" if args.dummy else "prices.db"))
    if args.today:
        if args.cmd != "build":
            raise SystemExit("--today は build だけで使えます（取得の日付は変えない）")
        if args.today == "latest":
            row = con.execute("SELECT MAX(date) FROM cap_daily").fetchone()
            if not row or not row[0]:
                raise SystemExit("DB に cap_daily の日付がありません")
            today = row[0]
        else:
            datetime.strptime(args.today, "%Y-%m-%d")
            today = args.today
        print(f"「今日」を {today} として生成します（確認用）")
    only_catalogs = [s.strip() for s in args.catalog.split(",") if s.strip()] if args.catalog else None
    if only_catalogs and (args.cmd != "fetch" or args.dummy):
        raise SystemExit("--catalog は fetch だけで使えます（--dummy とは併用しない）")
    if args.save_raw and not only_catalogs:
        raise SystemExit("--save-raw は fetch --catalog と一緒に使います")

    if args.cmd in ("all", "fetch"):
        seen = do_fetch(con, conf, args.dummy, ts, today, only_catalogs, args.save_raw)
        found = dealsm.detect(con, conf, today, ts, seen)
        con.commit()
        print(f"値下がり検知: {len(found)}件")
        if args.cmd == "all":
            do_post(con, conf, found, today)
    if args.cmd in ("all", "build"):
        n = site.build(con, conf, today, now.strftime("%Y-%m-%d %H:%M"))
        print(f"サイト生成: 商品ページ {n}件 → site/index.html")


if __name__ == "__main__":
    main()
