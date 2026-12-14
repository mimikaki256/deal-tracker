"""疑わしい商品（容量偽装・表示水増し・異常に安い）を取得直後に除外する"""
import statistics

from .specs import kind, unit_price


def filter_suspicious(items: list[dict], conf: dict, log=print) -> list[dict]:
    qc = conf.get("quality", {})
    ratio = qc.get("min_unit_price_ratio", 0.5)      # カテゴリ中央値の何割未満を異常とみなすか
    blocked = [s.lower() for s in qc.get("seller_blocklist", [])]
    cats = {c["id"]: c for c in conf["categories"]}

    # 単価の中央値はカテゴリごと。録画用ブルーレイ（disc）は 1枚の容量（25GB・50GB）で単価が数倍違うので、容量ごとに分けて見る
    # 充電池（cell）は単3・単4（種類）で単価が違うので、種類ごとに分けて見る
    gkey = lambda it, cat: ((it["category"], it["capacity_gb"]) if cat["metric"] == "disc"
                            else (it["category"], kind(cat, it["name"])) if cat["metric"] == "cell" else it["category"])
    ups: dict = {}
    for it in items:
        cat = cats[it["category"]]
        up = unit_price(cat["metric"], it["price"], it["capacity_gb"], it["mah"])
        it["_up"] = up
        if up:
            ups.setdefault(gkey(it, cat), []).append(up)
    medians = {k: statistics.median(v) for k, v in ups.items() if len(v) >= 8}

    kept, dropped = [], {"seller": 0, "mah": 0, "cheap": 0}
    for it in items:
        cat = cats[it["category"]]
        if any(b in (it["shop"] or "").lower() for b in blocked):
            dropped["seller"] += 1
            continue
        if cat["metric"] == "mah" and it["mah"] and it["mah"] > qc.get("max_mah", 30000):
            dropped["mah"] += 1
            continue
        med = medians.get(gkey(it, cat))
        if med and it["_up"] and it["_up"] < med * ratio:
            dropped["cheap"] += 1
            continue
        kept.append(it)
    for it in kept:
        it.pop("_up", None)
    log(f"品質フィルタ: {len(items)}件 → {len(kept)}件 "
        f"(出店者除外 {dropped['seller']} / 容量水増し {dropped['mah']} / 異常安値 {dropped['cheap']})")
    return kept
