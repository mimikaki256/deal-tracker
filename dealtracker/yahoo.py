"""Yahoo!ショッピング 商品検索API v3 から商品を取得（レート制限: 1クエリ/秒）"""
import html
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from .common import env
from .specs import extract

ENDPOINT = "https://shopping.yahooapis.jp/ShoppingWebService/V3/itemSearch"


class YahooError(RuntimeError):
    pass


def _request(params: dict, retry: bool = True) -> dict:
    url = ENDPOINT + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "deal-tracker/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 429 and retry:  # 短時間の回数制限。1分ほど待って1回だけやり直す
            time.sleep(65)
            return _request(params, retry=False)
        raise YahooError(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}") from e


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


def fetch_category(cat: dict, yconf: dict, log=print) -> list[dict]:
    found: dict[str, dict] = {}
    for kw in cat["searches"]:
        for page in range(1, yconf.get("pages", 1) + 1):
            try:
                raws = search(kw, cat, yconf, page)
            except YahooError as e:
                log(f"  [yahoo:{cat['id']}] '{kw}' p{page}: エラー {e}")
                time.sleep(max(yconf.get("sleep_sec", 1.2), 1.1))
                break
            kept = 0
            for raw in raws:
                item = to_item(raw, cat)
                if item and item["price"] > 0 and item["item_code"] != "yahoo::":
                    found[item["item_code"]] = item
                    kept += 1
            log(f"  [yahoo:{cat['id']}] '{kw}' p{page}: {len(raws)}件中 {kept}件 採用")
            time.sleep(max(yconf.get("sleep_sec", 1.2), 1.1))
            if len(raws) < yconf.get("hits", 30):
                break
    return list(found.values())
