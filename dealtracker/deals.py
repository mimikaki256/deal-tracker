"""値下がり・最安値の検知"""
import statistics
from datetime import datetime, timedelta

from . import db as dbm
from .common import JST


def _days_ago(date: str, n: int) -> str:
    d = datetime.strptime(date, "%Y-%m-%d") - timedelta(days=n)
    return d.strftime("%Y-%m-%d")


def price_stats(con, item_code: str, today: str, window_days: int, include_today: bool = False) -> dict | None:
    """過去 window_days 日の統計（既定では今日を除く）"""
    rows = [r for r in dbm.history(con, item_code, _days_ago(today, window_days))
            if include_today or r["date"] < today]
    if not rows:
        return None
    mins = [r["min_price"] for r in rows]
    return {
        "days": len(rows),
        "min": min(mins),
        "max": max(mins),
        "median": statistics.median(mins),
    }


def detect(con, conf: dict, today: str, ts: str, seen_codes: set[str]) -> list[dict]:
    """今回の取得で見えた商品のうち、条件を満たすものを deals に記録して返す"""
    dc = conf["deals"]
    found = []
    for code in seen_codes:
        item = con.execute("SELECT * FROM items WHERE item_code=?", (code,)).fetchone()
        if item is None or (item["review_count"] or 0) < dc["min_review_count"]:
            continue
        st = price_stats(con, code, today, dc["window_days"])
        if not st or st["days"] < dc["min_history_days"]:
            continue
        cur = item["last_price"]
        if cur >= st["min"]:  # 期間内最安を更新していなければ対象外
            continue
        drop_med = (st["median"] - cur) / st["median"] * 100
        prev = item["prev_price"] or cur
        drop_prev = (prev - cur) / prev * 100 if prev else 0
        if drop_med >= dc["drop_vs_median_pct"]:
            kind = "new_low"
        elif drop_prev >= dc["drop_vs_prev_pct"]:
            kind = "sudden_drop"
        else:
            continue
        if _in_cooldown(con, code, cur, ts, dc):
            continue
        con.execute(
            "INSERT INTO deals (item_code, ts, date, kind, price, ref_price, drop_pct) VALUES (?,?,?,?,?,?,?)",
            (code, ts, today, kind, cur, int(st["median"]), round(drop_med, 1)),
        )
        found.append({"item_code": code, "kind": kind, "price": cur, "median": st["median"],
                      "min_before": st["min"], "drop_pct": round(drop_med, 1), "drop_prev_pct": round(drop_prev, 1)})
    found.sort(key=lambda d: d["drop_pct"], reverse=True)
    return found


def _in_cooldown(con, code: str, price: int, ts: str, dc: dict) -> bool:
    since = (datetime.fromisoformat(ts) - timedelta(days=dc["cooldown_days"])).isoformat()
    last = con.execute(
        "SELECT price FROM deals WHERE item_code=? AND ts>=? ORDER BY ts DESC LIMIT 1", (code, since)
    ).fetchone()
    if last is None:
        return False
    # 前回通知よりさらに十分安くなっていれば再通知
    return price > last["price"] * (1 - dc["repost_if_lower_pct"] / 100)


def verdict(con, item_code: str, today: str, window_days: int = 30) -> tuple[str, str]:
    """商品ページ用の「買い時」判定 → (ラベル, CSSクラス)。今の価格を、window_days 日の日ごとの最安値の中央値・最安値と比べる"""
    item = con.execute("SELECT last_price FROM items WHERE item_code=?", (item_code,)).fetchone()
    rows = dbm.history(con, item_code, _days_ago(today, window_days))
    if item is None or len(rows) < 5:
        return ("データ収集中", "neutral")
    mins = [r["min_price"] for r in rows]
    cur, med, lo = item["last_price"], statistics.median(mins), min(mins)
    span = f"{window_days}日間の" if len(rows) >= window_days else f"記録した{len(rows)}日の"
    if max(mins) == lo and cur == lo:
        return (f"{span}値動きなし", "neutral")  # 値段が動かない出品を「最安値」と言わない
    if cur <= lo:
        return (f"{span}最安値", "good")
    # 比べる相手は平均ではなく中央値（日ごとの最安値の真ん中）。一時的な大きな値上げ・値下げに引っ張られないため。
    # 表示は「普段（の価格）」と書く（site.py の値下がり一覧の「普段の価格（中央値）」と同じ言い方）
    if cur < med * 0.97:
        return ("普段より安い", "good")
    if cur > med * 1.05:
        return ("普段より高い", "bad")
    return ("普段どおりの価格", "neutral")
