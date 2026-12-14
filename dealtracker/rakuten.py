"""楽天市場 商品検索API から商品を取得"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from .common import env
from .specs import extract

DEFAULT_ENDPOINT = "https://app.rakuten.co.jp/services/api/IchibaItem/Search/20220601"


class RakutenError(RuntimeError):
    pass


def _request(params: dict) -> dict:
    endpoint = env("RAKUTEN_ENDPOINT") or DEFAULT_ENDPOINT
    url = endpoint + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "deal-tracker/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            data = json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RakutenError(f"HTTP {e.code}: {body[:300]}") from e
    if "error" in data:
        raise RakutenError(f"{data.get('error')}: {data.get('error_description')}")
    return data


def search(keyword: str, cat: dict, rconf: dict, page: int = 1) -> list[dict]:
    app_id = env("RAKUTEN_APP_ID")
    if not app_id:
        raise RakutenError("RAKUTEN_APP_ID が未設定です（.env を確認）")
    params = {
        "applicationId": app_id,
        "keyword": keyword,
        "hits": rconf.get("hits", 30),
        "page": page,
        "sort": rconf.get("sort", "standard"),
        "availability": 1,
        "imageFlag": 1,
        "formatVersion": 2,
        "minPrice": cat.get("min_price", 1),
        "maxPrice": cat.get("max_price", 999999999),
    }
    if env("RAKUTEN_AFFILIATE_ID"):
        params["affiliateId"] = env("RAKUTEN_AFFILIATE_ID")
    if env("RAKUTEN_ACCESS_KEY"):
        params["accessKey"] = env("RAKUTEN_ACCESS_KEY")
    return _request(params).get("Items", [])


def to_item(raw: dict, cat: dict) -> dict | None:
    # formatVersion=1 の場合 {"Item": {...}} 形式
    if "Item" in raw and isinstance(raw["Item"], dict):
        raw = raw["Item"]
    spec = extract(cat, raw.get("itemName", ""))
    if spec is None:
        return None
    imgs = raw.get("mediumImageUrls") or []
    img = ""
    if imgs:
        img = imgs[0] if isinstance(imgs[0], str) else imgs[0].get("imageUrl", "")
    return {
        "item_code": raw["itemCode"],
        "category": cat["id"],
        "name": raw.get("itemName", "")[:200],
        "url": raw.get("itemUrl", ""),
        "affiliate_url": raw.get("affiliateUrl") or raw.get("itemUrl", ""),
        "image_url": img,
        "shop": raw.get("shopName", ""),
        "price": int(raw.get("itemPrice", 0)),
        "review_avg": float(raw.get("reviewAverage") or 0),
        "review_count": int(raw.get("reviewCount") or 0),
        "postage_included": 1 if int(raw.get("postageFlag", 1)) == 0 else 0,
        **spec,
    }


def fetch_category(cat: dict, rconf: dict, log=print) -> list[dict]:
    """カテゴリの全検索ワードを実行し、重複を除いた商品リストを返す"""
    found: dict[str, dict] = {}
    for kw in cat["searches"]:
        for page in range(1, rconf.get("pages", 1) + 1):
            try:
                raws = search(kw, cat, rconf, page)
            except RakutenError as e:
                log(f"  [{cat['id']}] '{kw}' p{page}: エラー {e}")
                time.sleep(rconf.get("sleep_sec", 1.2))
                break
            kept = 0
            for raw in raws:
                item = to_item(raw, cat)
                if item and item["price"] > 0:
                    found[item["item_code"]] = item
                    kept += 1
            log(f"  [{cat['id']}] '{kw}' p{page}: {len(raws)}件中 {kept}件 採用")
            time.sleep(rconf.get("sleep_sec", 1.2))
            if len(raws) < rconf.get("hits", 30):
                break
    return list(found.values())
