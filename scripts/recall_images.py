"""リコールの商品の写真を、消費者庁リコール情報サイトから 1 件 1 枚（代表の 1 枚目）だけ取り、小さくして data/recall_img/ に置く。

- 利用条件：消費者庁リコール情報サイトのコンテンツは PDL1.0（「このサイトについて」4.(1)。権利表記のあるものと
  シンボルマークは除く）。出典を書けば加工・商用利用できる。ページには出典と「加工して作成」を書く（recall.source_line）。
- 同じサイトは「他のウェブサイト中に組み込まれるようなリンク設定」を禁じているので、画像は直接リンクせず、ここで保存する。
- 写真の URL は /images/rci/img/product/<管理番号>_1.jpg（詳細ページの 1 枚目。型式が複数あっても 1 枚目を代表にする。ユーザーの指示 2026-12-20）。
- 写真の無いリコール（403・404 が返る）は data/recall_img/none.txt に書き、次からは取りにいかない。
- 応答の遅いサイトなので、数秒おきに少しずつ（--limit 件・--max-seconds 秒まで）。

使い方: python scripts/recall_images.py [--limit 40] [--interval 3] [--timeout 60] [--max-seconds 240]
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECALLS = ROOT / "data" / "recalls.json"
OUT = ROOT / "data" / "recall_img"
NONE = OUT / "none.txt"
URL = "https://www.recall.caa.go.jp/images/rci/img/product/{rcl}_1.jpg"
UA = "recall_fetch.py"  # recall_fetch.py と同じ（"python-urllib" を含むと 403 になる）
MAX_SIDE = 240          # 長い辺をこの大きさまで縮める（一覧と 1 件のページで 120px 以下で出す。高解像度の画面でも足りる）


def shrink(raw: bytes) -> bytes:
    from PIL import Image
    im = Image.open(io.BytesIO(raw))
    im = im.convert("RGB")
    im.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=78, optimize=True, progressive=True)
    return buf.getvalue()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--interval", type=float, default=3.0)
    ap.add_argument("--timeout", type=float, default=60)
    ap.add_argument("--max-seconds", type=float, default=240)
    a = ap.parse_args()
    if not RECALLS.exists():
        print("recalls.json がありません")
        return 0
    rs = json.loads(RECALLS.read_text(encoding="utf-8"))["recalls"]
    OUT.mkdir(parents=True, exist_ok=True)
    none = set(NONE.read_text(encoding="utf-8").split()) if NONE.exists() else set()
    todo = [r["rcl"] for r in rs if r["rcl"] not in none and not (OUT / f'{r["rcl"]}.jpg').exists()]
    print(f"写真の未取得 {len(todo)} 件（写真なし {len(none)} 件）。今回は最大 {a.limit} 件")
    start, got, miss, err = time.time(), 0, 0, 0
    for i, rcl in enumerate(todo[:a.limit]):
        if time.time() - start > a.max_seconds:
            print("時間の上限で止めます")
            break
        if i:
            time.sleep(a.interval)
        try:
            with urllib.request.urlopen(urllib.request.Request(URL.format(rcl=rcl), headers={"User-Agent": UA}), timeout=a.timeout) as res:
                raw, ctype = res.read(), res.headers.get("Content-Type", "")
        except urllib.error.HTTPError as x:
            if x.code in (403, 404):  # 写真の無いリコールは 403 が返る（詳細ページにも写真が無い。2026-12-20 実測）
                none.add(rcl)
                miss += 1
                continue
            print(f"{rcl}: HTTP {x.code}")
            err += 1
            continue
        except Exception as x:  # タイムアウトなど。次の回にまた試す
            print(f"{rcl}: {type(x).__name__}")
            err += 1
            continue
        if not ctype.startswith("image/"):
            none.add(rcl)
            miss += 1
            continue
        try:
            (OUT / f"{rcl}.jpg").write_bytes(shrink(raw))
            got += 1
        except Exception as x:  # 壊れた画像など
            print(f"{rcl}: 画像を読めません（{type(x).__name__}）")
            none.add(rcl)
            miss += 1
    NONE.write_text("\n".join(sorted(none)) + ("\n" if none else ""), encoding="utf-8")
    print(f"取得 {got} 件・写真なし {miss} 件・失敗 {err} 件")
    return 0


if __name__ == "__main__":
    sys.exit(main())
