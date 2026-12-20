"""確認用：リコール情報のページ（/recall/）だけを site/ に作る（全体の生成は 5〜6 分かかるので、recall.py を直したときの目視用）。

  python scripts/recall_build.py [--db <path>]   （既定は data/prices.db を読み取り専用で）

site/ の recall/ と assets/ だけを書き換える（ほかのページは消さない）。商品ページへのリンクは、全体の生成をしていなければ切れている。
置き換えの商品の名前を前後で比べるときは --names <file> で「ページ\t商品名」を書き出せる。
"""
import argparse
import re
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dealtracker import design, site  # noqa: E402
from dealtracker import recall as recallm  # noqa: E402
from dealtracker.common import DATA_DIR, SITE_DIR, load_config  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DATA_DIR / "prices.db"))
    ap.add_argument("--names", help="置き換えの商品の名前を「ページ\\t商品名」で書き出すファイル")
    ap.add_argument("--now", help="生成日時（\"2026-12-20 16:14\"。既定は今）。古い価格の注意書きの判定を試すとき")
    a = ap.parse_args()
    conf = load_config()
    con = sqlite3.connect(f"file:{Path(a.db).as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rc = recallm.load()
    if not rc:
        raise SystemExit("data/recalls.json がありません")
    shutil.rmtree(SITE_DIR / recallm.TOP, ignore_errors=True)
    (SITE_DIR / "assets").mkdir(parents=True, exist_ok=True)
    (SITE_DIR / "assets" / "style.css").write_text(site.CSS, encoding="utf-8")
    (SITE_DIR / "assets" / "favicon.svg").write_text(design.FAVICON, encoding="utf-8")
    (SITE_DIR / "assets" / "menu.js").write_text(design.MENU_JS, encoding="utf-8")
    site._SITE.update(conf["site"])
    site._SITE["recall_on"] = True
    heads, kin, ids = site._guide_heads(), site._form_kin(conf), {c["id"] for c in conf["categories"]}
    names = []

    def write(rel, html_):
        if a.names and rel.startswith(recallm.TOP + "/"):
            for ul in re.findall(r'<ul class="repl">(.*?)</ul>', html_, re.S):
                names.extend([(rel, n) for n in re.findall(r'<li><a href="[^"]*">([^<]*)</a>', ul)])
        site._write(rel, site._with_toc(rel, site._with_guides(heads, rel, html_, kin), ids).replace(design.LEAD, ""))
    made = recallm.build(conf, write, a.now or datetime.now().strftime("%Y-%m-%d %H:%M"), rc, con=con)
    print(f"リコールのページ: {len(made['urls']) if made else 0} 件（サイトマップに入るもの）")
    if a.names:
        Path(a.names).write_text("".join(f"{p}\t{n}\n" for p, n in names), encoding="utf-8")
        print(f"置き換えの商品の名前: {len(names)} 件 → {a.names}")


if __name__ == "__main__":
    main()
