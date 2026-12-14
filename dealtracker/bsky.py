"""Bluesky への投稿（無料）。BSKY_POST_ENABLED=1 でなければログ出力のみ（ドライラン）

- 認証: BSKY_HANDLE（例 xxx.bsky.social）と BSKY_APP_PASSWORD（アプリパスワード。本物のパスワードは使わない）
- リンクは本文中の URL に facet（リンク指定）を付けてクリック可能にする
- 本文は 300 文字（grapheme）まで。長いアフィリエイトURLは使わず、ブログの商品ページURLを載せる
"""
import json
import urllib.error
import urllib.request
from datetime import datetime, timezone

from .common import DATA_DIR, env, now_jst
from .specs import capacity_label, kind_name, unit_fmt, unit_price
from .xpost import shorten_name

PDS = "https://bsky.social/xrpc"


def compose(item, deal: dict, cat: dict, page_url: str) -> str:
    head = "【30日最安値】" if deal["kind"] == "new_low" else "【急な値下がり】"
    cap = capacity_label(item["capacity_gb"], item["mah"])
    kn = kind_name(cat, item["name"])  # SSD・HDD は種類（外付け・内蔵 M.2 など）を見出しに出す
    cap = f"{kn} {cap}" if kn else cap
    up = unit_price(cat["metric"], deal["price"], item["capacity_gb"], item["mah"])
    up_txt = f"（{unit_fmt(up)}{cat['unit_label']}）" if up else ""
    postage = "" if item["postage_included"] else "※送料別\n"
    for limit in (60, 40, 25, 15):
        text = (
            f"{head}{cap}\n"
            f"{shorten_name(item['name'], limit)}\n\n"
            f"{deal['price']:,}円{up_txt}\n"
            f"30日中央値 {int(deal['median']):,}円 → -{deal['drop_pct']}%\n"
            f"{postage}"
            f"価格推移 {page_url}\n"
            f"#PR"
        )
        if len(text) <= 290:
            return text
    return text


def _facets(text: str) -> list[dict]:
    """本文中の URL に link facet、#PR にタグ facet を付ける（位置は UTF-8 バイト）"""
    import re
    facets = []
    for m in re.finditer(r"https?://\S+", text):
        s = len(text[: m.start()].encode("utf-8"))
        facets.append({"index": {"byteStart": s, "byteEnd": s + len(m.group().encode("utf-8"))},
                       "features": [{"$type": "app.bsky.richtext.facet#link", "uri": m.group()}]})
    for m in re.finditer(r"#PR\b", text):
        s = len(text[: m.start()].encode("utf-8"))
        facets.append({"index": {"byteStart": s, "byteEnd": s + len(m.group().encode("utf-8"))},
                       "features": [{"$type": "app.bsky.richtext.facet#tag", "tag": "PR"}]})
    return facets


def _call(method: str, payload: dict, token: str = "") -> dict:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(f"{PDS}/{method}", data=json.dumps(payload).encode("utf-8"),
                                 headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Bluesky {method} 失敗 HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}") from e


def post(text: str) -> tuple[bool, str]:
    """(実投稿したか, 投稿URI or メッセージ)"""
    log_path = DATA_DIR / "bsky_posts.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    enabled = env("BSKY_POST_ENABLED") == "1"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(f"===== {now_jst().isoformat(timespec='seconds')} {'POST' if enabled else 'DRY-RUN'} "
                f"({len(text)}/300)\n{text}\n\n")
    if not enabled:
        return False, "dry-run"
    handle, pw = env("BSKY_HANDLE"), env("BSKY_APP_PASSWORD")
    if not handle or not pw:
        raise RuntimeError("BSKY_HANDLE / BSKY_APP_PASSWORD が未設定です")
    sess = _call("com.atproto.server.createSession", {"identifier": handle, "password": pw})
    record = {
        "$type": "app.bsky.feed.post", "text": text, "facets": _facets(text), "langs": ["ja"],
        "createdAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
    }
    res = _call("com.atproto.repo.createRecord",
                {"repo": sess["did"], "collection": "app.bsky.feed.post", "record": record},
                token=sess["accessJwt"])
    return True, res.get("uri", "")
