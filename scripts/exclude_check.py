"""除外語の誤除外の洗い出し（BACKLOG 7k）。

  python scripts/exclude_check.py <カタログID>... [--jans 2] [--seed 1] [--words ギフト,ブラシ] [--save raw.json | --load raw.json]

カタログごとに JAN を無作為に --jans 件 Yahoo で取得し（1 JAN 1 リクエスト。間隔は PRICELOG_API_INTERVAL）、
本番と同じ判定（capsules.match_offer）で「除外語」で外れた出品について、当たった除外語を数える。
--words の語（既定は短い語：ギフト・お試し・サンプル・ミニ・ケース・付き など）に当たった出品は、
その語を除外語から抜いたら採用になるかも出す（「ギフト対応」などの説明文に当たった誤除外の候補）。
"""
import argparse
import collections
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog_tool as ct  # noqa: E402
from catalog_tool import capsules, load_config, load_env, today_str  # noqa: E402

DEFAULT_WORDS = "ギフト,お試し,サンプル,ミニ,ケース,付き,歯ブラシ,ハブラシ,トライアル"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("catalogs", nargs="+")
    p.add_argument("--jans", type=int, default=2)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--words", default=DEFAULT_WORDS)
    p.add_argument("--save")
    p.add_argument("--load")
    a = p.parse_args()
    load_env()
    words = [w for w in a.words.split(",") if w]
    cats = {c["id"]: c for c in capsules.load_catalogs(load_config())}
    raw = json.loads(Path(a.load).read_text(encoding="utf-8")) if a.load else {}
    rnd = random.Random(a.seed)
    today = today_str()
    for cid in a.catalogs:
        cat = cats.get(cid)
        if cat is None:
            print(f"# {cid}：カタログが無い")
            continue
        pairs = [(fl, sku) for fl in cat["items"] for sku in fl["skus"]]
        if not a.load:
            raw[cid] = {}
            for fl, sku in rnd.sample(pairs, min(a.jans, len(pairs))):
                raw[cid][sku["jan"]] = ct._get({**ct._base(), "jan_code": sku["jan"], "results": 50, "sort": "+price"})
        hits = collections.Counter()
        cand = []
        total = excl = 0
        for fl, sku in pairs:
            for h in raw.get(cid, {}).get(sku["jan"], []):
                total += 1
                why = []
                if capsules.match_offer(cat, fl, sku, h, today, why) or why[0] != "除外語":
                    continue
                excl += 1
                n = capsules._norm(ct._clean(h.get("name", "")))
                hit = [k for k in cat.get("exclude", []) if capsules._norm(k) in n]
                hits.update(hit)
                short = [k for k in hit if any(w in k for w in words)]
                if short:
                    rest = dict(cat, exclude=[k for k in cat["exclude"] if k not in short])
                    adopt = capsules.match_offer(rest, fl, sku, h, today) is not None
                    cand.append((short, hit, adopt, ct._clean(h.get("name", ""))))
        print(f"# {cid}：出品 {total} 件・除外語で除外 {excl} 件")
        print("  当たった除外語：" + "、".join(f"{k} {c}" for k, c in hits.most_common()))
        for short, hit, adopt, name in cand:
            print(f"  - [{'/'.join(short)}]{'→採用になる' if adopt else ''} 他:{'/'.join(k for k in hit if k not in short)} | {name[:110]}")
    if a.save:
        Path(a.save).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    print(f"\nYahoo リクエスト {ct.REQUESTS} 件")


if __name__ == "__main__":
    main()
