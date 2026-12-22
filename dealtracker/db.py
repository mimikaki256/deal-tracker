"""SQLite: 商品・日次価格・検知した値下がり"""
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    item_code     TEXT PRIMARY KEY,
    category      TEXT NOT NULL,
    name          TEXT NOT NULL,
    url           TEXT,
    affiliate_url TEXT,
    image_url     TEXT,
    shop          TEXT,
    capacity_gb   REAL,
    mah           INTEGER,
    watts         REAL,
    speed         INTEGER,
    review_avg    REAL,
    review_count  INTEGER,
    postage_included INTEGER,
    last_price    INTEGER,
    prev_price    INTEGER,
    first_seen    TEXT,
    last_seen     TEXT
);
CREATE TABLE IF NOT EXISTS daily (
    item_code  TEXT NOT NULL,
    date       TEXT NOT NULL,
    min_price  INTEGER NOT NULL,
    last_price INTEGER NOT NULL,
    PRIMARY KEY (item_code, date)
);
CREATE TABLE IF NOT EXISTS deals (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    item_code  TEXT NOT NULL,
    ts         TEXT NOT NULL,
    date       TEXT NOT NULL,
    kind       TEXT NOT NULL,
    price      INTEGER NOT NULL,
    ref_price  INTEGER,
    drop_pct   REAL,
    posted     INTEGER DEFAULT 0,
    post_text  TEXT,
    post_id    TEXT
);
CREATE INDEX IF NOT EXISTS idx_daily_date ON daily(date);
CREATE INDEX IF NOT EXISTS idx_deals_item ON deals(item_code, ts);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    # cap_offers（20 万行以上）を catalog で引くたびに表を全部読んでいた（生成の約 7 割）。表があるときだけ索引を足す。
    # 索引の並びは (catalog, rowid) なので、カタログごとの行の順は表を全部読んだときと同じ（出力は変わらない）
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cap_offers'").fetchone():
        con.execute("CREATE INDEX IF NOT EXISTS idx_cap_offers_catalog ON cap_offers(catalog)")
    return con


def upsert_observation(con: sqlite3.Connection, item: dict, ts: str, date: str) -> None:
    """1回の取得結果を保存（items を更新し、daily の最安値を更新）"""
    row = con.execute("SELECT last_price, first_seen FROM items WHERE item_code=?", (item["item_code"],)).fetchone()
    prev_price = row["last_price"] if row else None
    first_seen = row["first_seen"] if row else ts
    con.execute(
        """INSERT INTO items (item_code, category, name, url, affiliate_url, image_url, shop,
                capacity_gb, mah, watts, speed, review_avg, review_count, postage_included,
                last_price, prev_price, first_seen, last_seen)
           VALUES (:item_code, :category, :name, :url, :affiliate_url, :image_url, :shop,
                :capacity_gb, :mah, :watts, :speed, :review_avg, :review_count, :postage_included,
                :price, :prev_price, :first_seen, :ts)
           ON CONFLICT(item_code) DO UPDATE SET
                category=excluded.category, name=excluded.name, url=excluded.url,
                affiliate_url=excluded.affiliate_url, image_url=excluded.image_url, shop=excluded.shop,
                capacity_gb=excluded.capacity_gb, mah=excluded.mah, watts=excluded.watts,
                speed=excluded.speed, review_avg=excluded.review_avg, review_count=excluded.review_count,
                postage_included=excluded.postage_included,
                prev_price=items.last_price, last_price=excluded.last_price, last_seen=excluded.last_seen""",
        {**item, "prev_price": prev_price, "first_seen": first_seen, "ts": ts},
    )
    con.execute(
        """INSERT INTO daily (item_code, date, min_price, last_price) VALUES (?, ?, ?, ?)
           ON CONFLICT(item_code, date) DO UPDATE SET
                min_price=MIN(daily.min_price, excluded.min_price), last_price=excluded.last_price""",
        (item["item_code"], date, item["price"], item["price"]),
    )


def history(con: sqlite3.Connection, item_code: str, since_date: str | None = None) -> list[sqlite3.Row]:
    if since_date:
        return con.execute(
            "SELECT date, min_price, last_price FROM daily WHERE item_code=? AND date>=? ORDER BY date",
            (item_code, since_date),
        ).fetchall()
    return con.execute(
        "SELECT date, min_price, last_price FROM daily WHERE item_code=? ORDER BY date", (item_code,)
    ).fetchall()
