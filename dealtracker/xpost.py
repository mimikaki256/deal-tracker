"""X (Twitter) への投稿。X_POST_ENABLED=1 でなければログ出力のみ（ドライラン）"""
import json
import urllib.error
import urllib.request

from . import xauth
from .common import DATA_DIR, env, now_jst
from .specs import capacity_label, kind_name, unit_fmt, unit_price

TWEET_URL = "https://api.x.com/2/tweets"
URL_WEIGHT = 23


def weighted_len(text: str) -> int:
    """X の文字数カウント（全角=2、URL=23）の近似"""
    total = 0
    for line in text.split("\n"):
        for word in line.split(" "):
            if word.startswith("http://") or word.startswith("https://"):
                total += URL_WEIGHT
                continue
            for ch in word:
                o = ord(ch)
                light = o <= 4351 or 8192 <= o <= 8205 or 8208 <= o <= 8223 or 8242 <= o <= 8247
                total += 1 if light else 2
        total += line.count(" ")
    total += text.count("\n")
    return total


def shorten_name(name: str, limit: int) -> str:
    # 【】や★などの装飾を除去して短く
    import re
    s = re.sub(r"【[^】]*】|\[[^\]]*\]|★|☆|◆|■|●|送料無料|ポイント\d+倍|あす楽|楽天\S*位", "", name)
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= limit else s[: limit - 1] + "…"


def compose(item, deal: dict, cat: dict, conf: dict, item_page_url: str = "") -> str:
    head = "【30日最安値】" if deal["kind"] == "new_low" else "【急な値下がり】"
    cap = capacity_label(item["capacity_gb"], item["mah"])
    kn = kind_name(cat, item["name"])  # SSD・HDD は種類（外付け・内蔵 M.2 など）を見出しに出す
    cap = f"{kn} {cap}" if kn else cap
    up = unit_price(cat["metric"], deal["price"], item["capacity_gb"], item["mah"])
    up_txt = f"（{unit_fmt(up)}{cat['unit_label']}）" if up else ""
    link = item_page_url if conf["x"].get("link_target") == "blog" and item_page_url else item["affiliate_url"]
    tags = " ".join(conf["x"].get("hashtags", []) + cat.get("tags", []))
    postage = "" if item["postage_included"] else "※送料別\n"

    for limit in (60, 45, 32, 22):
        text = (
            f"{head}{cap}\n"
            f"{shorten_name(item['name'], limit)}\n\n"
            f"💰 {deal['price']:,}円{up_txt}\n"
            f"📉 30日中央値 {int(deal['median']):,}円 → -{deal['drop_pct']}%\n"
            f"{postage}"
            f"{link}\n"
            f"{tags}"
        )
        if weighted_len(text) <= 280:
            return text
    return text


def post(text: str) -> tuple[bool, str]:
    """(実投稿したか, 投稿ID or メッセージ)"""
    log_path = DATA_DIR / "x_posts.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    enabled = env("X_POST_ENABLED") == "1"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(f"===== {now_jst().isoformat(timespec='seconds')} {'POST' if enabled else 'DRY-RUN'} "
                f"({weighted_len(text)}/280)\n{text}\n\n")
    if not enabled:
        return False, "dry-run"
    body = json.dumps({"text": text}).encode("utf-8")
    req = urllib.request.Request(TWEET_URL, data=body, method="POST", headers={
        "Authorization": "Bearer " + xauth.get_access_token(),
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            data = json.loads(res.read().decode("utf-8"))
            return True, data.get("data", {}).get("id", "")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"X 投稿失敗 HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}") from e
