"""手元のデータからわかる買い時：カテゴリごとの「前日より値下がりした回数」を曜日別・日付別に数える

推測や一般論は書かない。DB の数字だけを使い、次の条件をすべて満たすときだけ「〇曜日に値下がりが多い」と言う。
  - 記録した日数が MIN_DAYS（28 日 = 各曜日 4 回）以上
  - 値下がりの回数が MIN_EVENTS 以上
  - いちばん多い 1 日に値下がりの MAX_ONE_DAY_SHARE を超える分が集まっていない（1 回のセールを「曜日の傾向」と言わない）
  - 曜日ごとの回数の偏りが偶然では起きにくい（比べた商品数に比例すると見たときのカイ二乗検定で p < P_LIMIT）
  - その曜日（日付）の 1 回ずつを見ても、REPEAT_SHARE 以上の回で全体の割合より多く値下がりしている
    （同じ店の同じ商品の出品がまとめて下がると回数は独立でなくなり検定が甘くなるため、日ごとの繰り返しで確かめる）
「5 と 0 のつく日」も同じ条件で、ほかの日と比べる。満たさないときは「差は見られない」とする。

値下がり 1 回 = ある商品（カタログはある出品×種類の 1 杯あたり等）の、その日の最安値が前日の最安値より下がったこと。
前日の記録がない日は比べない（取得の抜けた日を数えない）。曜日・日付ごとの「比べた数」で割って見る。

  python -m dealtracker.buytime [DB のパス]   … 集計を表で出す（確かめ用）
"""
import math
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date as _date

MIN_DAYS = 28
MIN_EVENTS = 30
MAX_ONE_DAY_SHARE = 1 / 3
P_LIMIT = 0.01
REPEAT_SHARE = 0.75
WEEKDAYS = "月火水木金土日"


def _rows(con):
    """(カテゴリ, 商品のキー, 日付, 最安値) を返す。items のカテゴリと、cap_daily のカタログ（1 杯あたり等の単価）"""
    for r in con.execute("SELECT i.category, d.item_code, d.date, d.min_price FROM daily d JOIN items i USING(item_code)"):
        yield r[0], r[1], r[2], r[3]
    try:
        cur = con.execute("SELECT o.catalog, d.offer || '/' || d.series, d.date, d.min_price * 1.0 / d.cups "
                          "FROM cap_daily d JOIN cap_offers o ON o.id = d.offer WHERE d.cups > 0 AND d.min_price IS NOT NULL")
    except sqlite3.OperationalError:
        return
    for r in cur:
        yield r[0], r[1], r[2], r[3]


def collect(con) -> dict:
    """カテゴリ → {first, last, days, drops: Counter(日付), pairs: Counter(日付)}"""
    hist = defaultdict(list)
    dates = defaultdict(set)
    for cat, key, d, p in _rows(con):
        hist[(cat, key)].append((d, p))
        dates[cat].add(d)
    out = {cat: {"first": min(ds), "last": max(ds), "days": len(ds), "drops": Counter(), "pairs": Counter()}
           for cat, ds in dates.items()}
    for (cat, _), h in hist.items():
        h.sort()
        o = out[cat]
        for (d0, p0), (d1, p1) in zip(h, h[1:]):
            if (_date.fromisoformat(d1) - _date.fromisoformat(d0)).days != 1:
                continue
            o["pairs"][d1] += 1
            if p1 < p0:
                o["drops"][d1] += 1
    return out


def _chi2_sf(x: float, df: int) -> float:
    """カイ二乗分布の上側確率（df は 1 か偶数）"""
    if df == 1:
        return math.erfc(math.sqrt(x / 2))
    t, s, term = x / 2, 0.0, 1.0
    for k in range(df // 2):
        if k:
            term *= t / k
        s += term
    return math.exp(-t) * s


def _test(groups_drops: list[int], groups_pairs: list[int]) -> float | None:
    """値下がりの回数が比べた数に比例して散らばると見たときの p 値"""
    total_d, total_p = sum(groups_drops), sum(groups_pairs)
    if not total_d or not total_p:
        return None
    x2 = 0.0
    for dn, pn in zip(groups_drops, groups_pairs):
        e = total_d * pn / total_p
        if e > 0:
            x2 += (dn - e) ** 2 / e
    return _chi2_sf(x2, len(groups_drops) - 1)


def summarize(stat: dict) -> dict:
    """曜日別・5 と 0 のつく日の集計と、傾向を言ってよいか（finding）を返す"""
    wd_d, wd_p, wd_n = [0] * 7, [0] * 7, [0] * 7
    g50_d, g50_p = [0, 0], [0, 0]  # [5と0のつく日, ほかの日]
    for d, n in stat["pairs"].items():
        dt = _date.fromisoformat(d)
        wd_p[dt.weekday()] += n
        g50_p[0 if dt.day % 5 == 0 else 1] += n
    for d, n in stat["drops"].items():
        dt = _date.fromisoformat(d)
        wd_d[dt.weekday()] += n
        g50_d[0 if dt.day % 5 == 0 else 1] += n
    for d in stat["pairs"]:
        wd_n[_date.fromisoformat(d).weekday()] += 1
    total = sum(stat["drops"].values())
    top_day, top_n = (stat["drops"].most_common(1) or [(None, 0)])[0]
    p_wd = _test(wd_d, wd_p)
    p_50 = _test(g50_d, g50_p)
    reasons = []
    if stat["days"] < MIN_DAYS:
        reasons.append(f"記録が{stat['days']}日で{MIN_DAYS}日に届かない")
    if total < MIN_EVENTS:
        reasons.append(f"値下がりが{total}回で少ない")
    if total and top_n / total > MAX_ONE_DAY_SHARE:
        reasons.append(f"{top_day}の1日に{top_n}回（{top_n * 100 // total}%）が集まっている")
    finding = None
    if not reasons:
        rate = [d / p if p else 0 for d, p in zip(wd_d, wd_p)]
        base = total / sum(wd_p)
        def repeats(pick) -> bool:
            ds = [d for d in stat["pairs"] if pick(_date.fromisoformat(d))]
            above = sum(1 for d in ds if stat["drops"][d] / stat["pairs"][d] > base)
            return bool(ds) and above / len(ds) >= REPEAT_SHARE
        i = max(range(7), key=rate.__getitem__)
        if p_wd is not None and p_wd < P_LIMIT and repeats(lambda dt: dt.weekday() == i):
            finding = f"{WEEKDAYS[i]}曜日に値下がりが多い（比べた{wd_p[i]}件中{wd_d[i]}回、全体は{sum(wd_p)}件中{total}回）"
        elif p_50 is not None and p_50 < P_LIMIT and g50_p[0] and g50_d[0] / g50_p[0] > base \
                and repeats(lambda dt: dt.day % 5 == 0):
            finding = f"5と0のつく日に値下がりが多い（比べた{g50_p[0]}件中{g50_d[0]}回、ほかの日は{g50_p[1]}件中{g50_d[1]}回）"
        else:
            reasons.append("曜日・日付による差は偶然の範囲")
    return {"first": stat["first"], "last": stat["last"], "days": stat["days"], "drops": total,
            "compared": sum(stat["pairs"].values()), "top_day": top_day, "top_n": top_n,
            "wd_days": wd_n, "wd_drops": wd_d, "wd_pairs": wd_p, "g50_drops": g50_d, "g50_pairs": g50_p,
            "p_weekday": p_wd, "p_50": p_50, "finding": finding, "reasons": reasons}


def category_notes(con) -> dict[str, str]:
    """カテゴリ → カテゴリのページ・商品ページの「買い時」の横に出せる一文。傾向を言える条件を満たすカテゴリだけ入る
    （集計は DB 全体を 1 回読むので、生成のはじめに 1 回だけ呼ぶ）"""
    out = {}
    for cat, stat in collect(con).items():
        s = summarize(stat)
        if s["finding"]:
            out[cat] = f"{s['first']}〜{s['last']}の{s['days']}日の記録では、{s['finding']}。"
    return out


def main(argv: list[str]) -> None:
    path = argv[1] if len(argv) > 1 else "data/prices.db"
    con = sqlite3.connect(path)
    for cat, stat in sorted(collect(con).items()):
        if stat["days"] < 14:
            continue
        s = summarize(stat)
        print(f"{cat}: {s['first']}〜{s['last']} {s['days']}日 比べた{s['compared']}件 値下がり{s['drops']}回 "
              f"最多の日 {s['top_day']} {s['top_n']}回")
        print("  曜日     " + " ".join(f"{w:>5}" for w in WEEKDAYS))
        print("  日数     " + " ".join(f"{n:>5}" for n in s["wd_days"]))
        print("  値下がり " + " ".join(f"{n:>5}" for n in s["wd_drops"]))
        print("  比べた数 " + " ".join(f"{n:>5}" for n in s["wd_pairs"]))
        print(f"  5と0のつく日 {s['g50_drops'][0]}/{s['g50_pairs'][0]}  ほか {s['g50_drops'][1]}/{s['g50_pairs'][1]}  "
              f"p(曜日)={s['p_weekday'] if s['p_weekday'] is None else round(s['p_weekday'], 4)} "
              f"p(5と0)={s['p_50'] if s['p_50'] is None else round(s['p_50'], 4)}")
        print("  → " + (s["finding"] or "傾向は言えない：" + "・".join(s["reasons"])))


if __name__ == "__main__":
    main(sys.argv)
