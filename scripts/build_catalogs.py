"""カタログ（catalogs/*.json）のページだけを生成する（全体の生成 run.py build は 11〜15 分かかるので、確認用）。

  python scripts/build_catalogs.py [<カタログ名> ...] --out <出力先> [--db <DB のパス>] [--today YYYY-MM-DD|latest]
                                   [--updated "YYYY-MM-DD HH:MM"] [--late-from <全体の生成の出力先>]
                                   [--compare <別の出力先>] [--show 20]

  カタログ名は catalogs/*.json の id（複数可。省略で全部）。<出力先>/<カタログの dir>/ に一覧と商品のページを書く
  （出力先の中の、そのカタログのフォルダだけを消してから書く。ほかのファイルは消さない）。
  DB は既定で data/prices.db。読むだけだが、本物を使わずコピーを渡すこと（connect が表を整えることがある）。
  --today の既定は latest（DB の cap_daily の最新の日付。run.py build --today latest と同じ）。
  --updated はページの「更新: 」の時刻（既定は今の時刻）。全体の生成と突き合わせるときは同じ値にする。

  全体の生成との違い（ページの中身は site.build のカタログの段と同じ関数・同じ書き方で作る）:
  - 「種類からさがす」の menu.json?v= と型番検索の data-v= の版は全体の生成でしか決まらないので、仮の文字
    （zzMENUVzzz・zzMODELVzz）のまま書く。--late-from に全体の生成の出力先（例 site/）を渡すと、そこの
    index.html から版を読んで差し替える
  - フッターのリコール情報のリンクは data/recalls.json が読めるかで決める（全体の生成はページを作れたかで決める）

  --compare <別の出力先>：同じカタログのページを突き合わせ、title・description が変わったページの数と例、
  増えた・消えたページの数、中身（「更新: 」の時刻と menu.json・型番検索の版を除く）が違うページの数を出す。
  例（catalogs/*.json や capsules.py を直す前後の比較）:
    python scripts/build_catalogs.py dolce-gusto alkaline --out ../before --db ../w2db/prices.db --updated "2026-12-29 05:00"
    （直す）
    python scripts/build_catalogs.py dolce-gusto alkaline --out ../after --db ../w2db/prices.db --updated "2026-12-29 05:00" --compare ../before
"""
import argparse
import html
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from dealtracker import capsules, db as dbm, models, site  # noqa: E402
from dealtracker.common import DATA_DIR, load_config, now_jst  # noqa: E402

TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S)
DESC_RE = re.compile(r'<meta name="description" content="(.*?)"', re.S)
UPDATED_RE = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}|(?<=menu\.json\?v=)\w{10}|(?<=data-v=\")\w{10}")  # 更新時刻と版（--late-from の有無）は比べない


def _late_values(ref: Path) -> dict:
    """全体の生成の出力先から、仮の文字の版を読む"""
    out = {}
    for p in [ref / "index.html", *ref.glob("*/index.html"), *ref.glob("*/*/index.html")]:
        t = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
        if site.MENU_V not in out and (m := re.search(r"menu\.json\?v=(\w{10})", t)):
            out[site.MENU_V] = m.group(1)
        if models.DATA_V not in out and (m := re.search(r'class="mfind"[^>]*data-v="(\w{10})"', t)):
            out[models.DATA_V] = m.group(1)
        if len(out) == 2:
            break
    return out


def build(con, conf, cats: list[dict], today: str, updated: str, out: Path) -> int:
    """site.build のカタログの段（capsules.build_pages）だけを、out に向けて行う。書いたページの数を返す"""
    from dealtracker import recall as recallm
    heads = site._guide_heads()  # articles/ は SITE_DIR の隣から読むので、書き先を変える前に読む
    site.SITE_DIR = out  # site._write の書き先
    site._LATE.clear()   # 仮の文字は差し替えずにそのまま書く（_PENDING を使わない）
    site._PENDING.clear()
    site._DIRS.clear()
    site._NAV.clear()
    site._SITE.update(conf["site"])
    site._SITE["recall_on"] = bool(recallm.load())
    allc = capsules.load_catalogs(conf)
    site._cross_units(conf, allc)
    live = {cg["id"] for cg in allc if capsules._current(con, cg["id"], today)}
    conf["_live"] = live
    for x in conf.get("cross_pages", []):
        x["_off"] = sum(c in live for c in x["catalogs"]) < 2
    for cg in cats:
        shutil.rmtree(out / cg["dir"], ignore_errors=True)
    # 375px の確認でページを開いたとき、本番と同じ CSS で見えるように（無いと表が素のままで横にはみ出して見える）
    (out / "assets").mkdir(parents=True, exist_ok=True)
    (out / "assets" / "style.css").write_text(site.CSS, encoding="utf-8")
    n = 0
    base = site.page_writer(conf, heads)

    def write(rel, text):
        nonlocal n
        n += 1
        base(rel, text)
    for cg in cats:
        capsules.build_pages(con, conf, cg, today, updated, write)
    return n


def _pages(out: Path, cats: list[dict]) -> dict[str, Path]:
    return {p.relative_to(out).as_posix(): p for cg in cats for p in (out / cg["dir"]).rglob("*.html")}


def _head(text: str) -> tuple[str, str]:
    t, d = TITLE_RE.search(text), DESC_RE.search(text)
    return (html.unescape(t.group(1)) if t else "", html.unescape(d.group(1)) if d else "")


def compare(a: Path, b: Path, cats: list[dict], show: int) -> None:
    """a（今回）と b（比較先）の、同じカタログのページを突き合わせる"""
    pa, pb = _pages(a, cats), _pages(b, cats)
    common = sorted(pa.keys() & pb.keys())
    tch, dch, body = [], [], 0
    for rel in common:
        ta, tb = pa[rel].read_text(encoding="utf-8"), pb[rel].read_text(encoding="utf-8")
        (h1, d1), (h2, d2) = _head(ta), _head(tb)
        if h1 != h2:
            tch.append((rel, h2, h1))
        if d1 != d2:
            dch.append((rel, d2, d1))
        if UPDATED_RE.sub("", ta) != UPDATED_RE.sub("", tb):
            body += 1
    print(f"[compare] 共通 {len(common)} ページ / 増えた {len(pa.keys() - pb.keys())} / 消えた {len(pb.keys() - pa.keys())}")
    print(f"[compare] title が変わった {len(tch)} / description が変わった {len(dch)} / 中身が違う（更新時刻・版を除く） {body}")
    for label, xs in (("title", tch), ("description", dch)):
        for rel, old, new in xs[:show]:
            print(f"  {label} {rel}\n    前({len(old)}): {old}\n    後({len(new)}): {new}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("catalogs", nargs="*", help="catalogs/*.json の id（省略で全部）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--db", default=str(DATA_DIR / "prices.db"))
    ap.add_argument("--today", default="latest")
    ap.add_argument("--updated")
    ap.add_argument("--late-from")
    ap.add_argument("--compare")
    ap.add_argument("--show", type=int, default=20)
    args = ap.parse_args()

    conf = load_config()
    con = dbm.connect(Path(args.db))
    today = args.today
    if today == "latest":
        today = con.execute("SELECT MAX(date) FROM cap_daily").fetchone()[0]
    else:
        datetime.strptime(today, "%Y-%m-%d")
    updated = args.updated or now_jst().strftime("%Y-%m-%d %H:%M")
    allc = capsules.load_catalogs(conf)
    byid = {c["id"]: c for c in allc}
    bad = [c for c in args.catalogs if c not in byid]
    if bad:
        raise SystemExit(f"カタログが見つかりません: {', '.join(bad)}")
    cats = [byid[c] for c in args.catalogs] if args.catalogs else allc
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    n = build(con, conf, cats, today, updated, out)
    if args.late_from:
        vals = _late_values(Path(args.late_from))
        for p in _pages(out, cats).values():
            t = p.read_bytes()
            u = t
            for k, v in vals.items():
                u = u.replace(k.encode(), v.encode())
            if u != t:
                p.write_bytes(u)
        print(f"版を差し替え: {', '.join(f'{k}→{v}' for k, v in vals.items()) or '（見つからない）'}")
    print(f"{len(cats)} カタログ・{n} ページを {out} に書きました（今日={today}、更新={updated}）")
    if args.compare:
        compare(out, Path(args.compare).resolve(), cats, args.show)


if __name__ == "__main__":
    main()
