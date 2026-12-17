"""Yahoo!ショッピング 商品検索API v3 から商品を取得（レート制限: 1クエリ/秒）"""
import html
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .common import env
from .specs import extract

ENDPOINT = "https://shopping.yahooapis.jp/ShoppingWebService/V3/itemSearch"


class YahooError(RuntimeError):
    pass


# この実行での問い合わせの集計（取得が時間切れになった原因を、ログで見分けるため。BACKLOG 7ac）
STATS = {"requests": 0, "limited": 0, "before_catalogs": 0, "waited": 0.0, "busy": 0.0, "slowest": 0.0}
LIMIT_WAIT = 65  # 429（回数制限）のあとに待つ秒数
# 問い合わせの開始から開始までの最短の間隔（秒）。60 秒に 30 回ほどで 429 になる（2026-12-17 のログ：ガジェットの取得で
# 出た 6 回とも、直前の 60 秒が 29〜30 回。1.2 秒の休み＋応答 0.8 秒＝約 2 秒間隔だった）ので、25 回までにする
MIN_GAP = 2.4


def stats_text() -> str:
    n = STATS["requests"]
    return (f"{n} 回・429 は {STATS['limited']} 回（待ち 計 {STATS['waited']:.0f} 秒）・"
            f"応答 平均 {STATS['busy'] / n if n else 0:.1f} 秒・最長 {STATS['slowest']:.1f} 秒")


STALE_LOCK_SEC = 60


def _acquire(lock: str) -> None:
    """lock ファイルを O_CREAT|O_EXCL で作る。60 秒以上前の古い lock は消して取り直す"""
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock) > STALE_LOCK_SEC:
                    os.remove(lock)
                    continue
            except FileNotFoundError:
                continue
            time.sleep(0.2)


def _urlopen_json(req) -> dict:
    """1 リクエスト。環境変数 PRICELOG_YAHOO_LOCK（lock ファイルのパス）があれば、全プロセス共通で間隔を空ける

    並行作業用：lock を取り、lock の隣の「.last」ファイルにある最後のリクエスト時刻から
    PRICELOG_YAHOO_GLOBAL_INTERVAL 秒（既定 2.2）以上空けてからリクエストし、時刻を書いて lock を外す。
    環境変数が無いとき（本番）はそのままリクエストする
    """
    lock = os.environ.get("PRICELOG_YAHOO_LOCK")
    if not lock:
        with urllib.request.urlopen(req, timeout=30) as res:
            return json.loads(res.read().decode("utf-8"))
    interval = float(os.environ.get("PRICELOG_YAHOO_GLOBAL_INTERVAL", "2.2"))
    last_path = lock + ".last"
    _acquire(lock)
    try:
        try:
            with open(last_path, encoding="utf-8") as f:
                last = float(f.read().strip() or 0)
        except (FileNotFoundError, ValueError):
            last = 0.0
        wait = last + interval - time.time()
        if wait > 0:
            time.sleep(min(wait, interval))
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                return json.loads(res.read().decode("utf-8"))
        finally:
            with open(last_path, "w", encoding="utf-8") as f:
                f.write(f"{time.time():.3f}")
            if os.environ.get("PRICELOG_YAHOO_LOCK_LOG"):
                print(f"[yahoo-lock] pid={os.getpid()} done={time.time():.3f} waited={max(wait, 0):.2f}", flush=True)
    finally:
        try:
            os.remove(lock)
        except FileNotFoundError:
            pass


def _request(params: dict, retry: bool = True) -> dict:
    url = ENDPOINT + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "deal-tracker/0.1"})
    started = time.monotonic()
    try:
        try:
            return _urlopen_json(req)
        finally:
            took = time.monotonic() - started
            STATS["requests"] += 1
            STATS["busy"] += took
            STATS["slowest"] = max(STATS["slowest"], took)
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except (OSError, http.client.HTTPException):  # 返事の本文が読めなくても、429 の待ち直しは続ける
            body = ""
        if e.code == 429:
            STATS["limited"] += 1
            # 回数制限の種類（1 分あたりか、合計か）を見分けるため、Yahoo の返事と制限のヘッダーをログに残す（BACKLOG 7ac）
            why = " ".join([body, *(f"{k}: {v}" for k, v in e.headers.items() if re.search("limit|retry", k, re.I))])
            appid = str(params.get("appid") or "")
            why = re.sub(r"\s+", " ", why.replace(appid, "***") if appid else why)[:200]
            print(f"  [yahoo] 429 の返事: {why}")
            print(f"  [yahoo] 429（回数制限）{'。' + str(LIMIT_WAIT) + ' 秒待ってやり直す' if retry else '。やり直しても同じ'}")
        if e.code == 429 and retry:  # 短時間の回数制限。1分ほど待って1回だけやり直す（待つ間は lock を持たない）
            time.sleep(LIMIT_WAIT)
            STATS["waited"] += LIMIT_WAIT
            return _request(params, retry=False)
        raise YahooError(f"HTTP {e.code}: {body[:300]}") from e


def search(keyword: str, cat: dict, yconf: dict, page: int = 1) -> list[dict]:
    appid = env("YAHOO_CLIENT_ID")
    if not appid:
        raise YahooError("YAHOO_CLIENT_ID が未設定です（.env を確認）")
    results = yconf.get("hits", 30)
    params = {
        "appid": appid,
        "query": keyword,
        "results": results,
        "start": (page - 1) * results + 1,
        "sort": yconf.get("sort", "-review_count"),
        "in_stock": "true",
        "condition": "new",
        "price_from": cat.get("min_price", 1),
        "price_to": cat.get("max_price", 999999999),
        "image_size": 146,
    }
    if env("YAHOO_VC_AFFILIATE_ID"):  # バリューコマース経由のアフィリエイト
        params["affiliate_type"] = "vc"
        params["affiliate_id"] = env("YAHOO_VC_AFFILIATE_ID")
    return _request(params).get("hits", [])


def to_item(raw: dict, cat: dict) -> dict | None:
    # Yahoo の商品名には「&amp;」などの文字参照がそのまま入っていることがある（表示時に二重に escape されないよう、ここで戻す）
    name = html.unescape(raw.get("name", ""))
    spec = extract(cat, name)
    if spec is None:
        return None
    seller = raw.get("seller") or {}
    review = raw.get("review") or {}
    image = raw.get("image") or {}
    price = int(raw.get("price") or 0)
    return {
        "item_code": f"yahoo:{seller.get('sellerId', '')}:{raw.get('code', '')}",
        "category": cat["id"],
        "name": name[:200],
        "url": raw.get("url", ""),
        "affiliate_url": raw.get("url", ""),
        "image_url": image.get("medium") or (raw.get("exImage") or {}).get("url", ""),
        "shop": html.unescape(seller.get("name", "")),
        "price": price,
        "review_avg": float(review.get("rate") or 0),
        "review_count": int(review.get("count") or 0),
        "postage_included": 1 if (raw.get("shipping") or {}).get("code") == 2 else 0,
        **spec,
    }


def _pause(started: float, yconf: dict) -> None:
    time.sleep(max(MIN_GAP - (time.monotonic() - started), yconf.get("sleep_sec", 1.2), 1.1))


def fetch_category(cat: dict, yconf: dict, log=print) -> list[dict]:
    found: dict[str, dict] = {}
    for kw in cat["searches"]:
        for page in range(1, yconf.get("pages", 1) + 1):
            started = time.monotonic()
            try:
                raws = search(kw, cat, yconf, page)
            except YahooError as e:
                log(f"  [yahoo:{cat['id']}] '{kw}' p{page}: エラー {e}")
                _pause(started, yconf)
                break
            kept = 0
            for raw in raws:
                item = to_item(raw, cat)
                if item and item["price"] > 0 and item["item_code"] != "yahoo::":
                    found[item["item_code"]] = item
                    kept += 1
            log(f"  [yahoo:{cat['id']}] '{kw}' p{page}: {len(raws)}件中 {kept}件 採用")
            _pause(started, yconf)
            if len(raws) < yconf.get("hits", 30):
                break
    return list(found.values())
