"""APIキーなしで動作確認するためのダミーデータ（過去45日分の価格履歴を生成）"""
import random
from datetime import datetime, timedelta

from . import db as dbm

BRANDS_SSD = ["Crucial", "Samsung", "WD", "Kioxia", "SanDisk", "Transcend", "Lexar"]
BRANDS_SD = ["SanDisk", "Samsung", "Kioxia", "Lexar", "Transcend"]
BRANDS_BAT = ["Anker", "CIO", "UGREEN", "エレコム", "cheero", "Belkin"]


def _items():
    out = []
    for b in BRANDS_SSD:
        for cap, base in [(500, 7000), (1000, 11000), (2000, 19000), (4000, 38000)]:
            label = f"{cap // 1000}TB" if cap >= 1000 else f"{cap}GB"
            out.append(("ssd", f"{b} 内蔵SSD {label} M.2 NVMe Gen4 最大7000MB/s 国内正規品", cap, None, base))
    for b in BRANDS_SD:
        for cap, base in [(128, 1600), (256, 2900), (512, 5600), (1000, 11000)]:
            label = f"{cap // 1000}TB" if cap >= 1000 else f"{cap}GB"
            out.append(("microsd", f"{b} microSDXC {label} UHS-I U3 V30 A2 最大190MB/s Switch対応", cap, None, base))
    for b in BRANDS_BAT:
        for mah, base in [(5000, 2500), (10000, 3500), (20000, 5500), (27650, 9000)]:
            out.append(("battery", f"{b} モバイルバッテリー {mah:,}mAh PD 30W 急速充電 USB-C", None, mah, base))
    return out


def seed(con, today: str, days: int = 45, seed_value: int = 42) -> list[dict]:
    """過去 days 日分の履歴を作り、今日の観測（一部は急落）を返す"""
    rng = random.Random(seed_value)
    t0 = datetime.strptime(today, "%Y-%m-%d")
    today_obs = []
    for idx, (cat, name, cap, mah, base) in enumerate(_items()):
        base = int(base * rng.uniform(0.85, 1.2))
        code = f"dummyshop:{cat}-{idx:03d}"
        item = {
            "item_code": code, "category": cat, "name": name, "url": "#", "affiliate_url": "#",
            "image_url": "", "shop": rng.choice(["ダミー電機", "サンプルPCショップ", "テストストア"]),
            "capacity_gb": cap, "mah": mah, "watts": 30.0 if mah else None,
            "speed": 7000 if cat == "ssd" else (190 if cat == "microsd" else None),
            "review_avg": round(rng.uniform(3.8, 4.8), 2), "review_count": rng.randint(5, 3000),
            "postage_included": rng.choice([1, 1, 1, 0]),
        }
        price = base
        for d in range(days, 0, -1):
            day = (t0 - timedelta(days=d)).strftime("%Y-%m-%d")
            price = int(max(base * 0.85, min(base * 1.15, price * rng.uniform(0.97, 1.03))))
            dbm.upsert_observation(con, {**item, "price": price}, f"{day}T09:00:00+09:00", day)
        # 今日: 約1割を急落させる
        if rng.random() < 0.10:
            today_price = int(base * rng.uniform(0.62, 0.8))
        else:
            today_price = int(price * rng.uniform(0.98, 1.02))
        today_obs.append({**item, "price": today_price // 10 * 10})
    con.commit()
    return today_obs
