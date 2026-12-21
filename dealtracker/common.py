"""共通: パス・設定・環境変数・日時"""
import html
import json
import os
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SITE_DIR = ROOT / "site"
JST = timezone(timedelta(hours=9))


OPEN_BRACKETS = {"（": "）", "(": "）", "「": "」", "『": "』", "【": "】", "＜": "＞", "［": "］", "〈": "〉", "《": "》"}


def open_brackets(t: str) -> list[tuple[int, str]]:
    """閉じていない括弧の [(位置, 閉じる字)]（外側から）。全角と半角の丸括弧は同じものとして数える（公式の題名に混ざっている）"""
    st: list = []
    for i, c in enumerate(t):
        if c in OPEN_BRACKETS:
            st.append((i, OPEN_BRACKETS[c]))
        else:
            c = "）" if c == ")" else c
            if st and st[-1][1] == c:
                st.pop()
    return st


def close_cut(t: str, limit: int) -> str:
    """途中で切った文字列 t に「…」を付ける。括弧が開いたままなら「…」の後ろで閉じる（「(250W, 6 Ports…)」）。
    閉じる字も入れて limit 字に収まるように、括弧の中の区切り（読点・スラッシュ・空白）まで戻す。
    括弧の中が 3 字も残らないときは、括弧の前で切る"""
    seps = " 　,、/／・"
    t = t.rstrip(seps + "(（")
    while st := open_brackets(t):
        i = st[-1][0]
        end = "".join(")" if t[p] == "(" else c for p, c in reversed(st))
        cut = re.sub(r"[ 　,、/／]+\d$", "", t)  # 「(100W, 3 Ports」が「3」で切れたら、その数字は残さない
        t = cut if len(cut) > i + 3 else t
        inner = t[i + 1:].strip(seps)
        if len(inner) >= 3 and len(t) + 1 + len(end) <= limit:
            return t + "…" + end
        if len(inner) >= 3 and len(t) + len(end) <= limit:  # 1 字だけ足りないときは「…」を省いて、中身を残す（「(22.5W)」）
            return t + end
        k = max(t.rfind(c, i + 1) for c in seps)
        t = (t[:k] if len(inner) >= 3 and k > i else t[:i]).rstrip(seps + "(（")
    return t + "…"


def now_jst() -> datetime:
    return datetime.now(JST)


def today_str(dt: datetime | None = None) -> str:
    return (dt or now_jst()).strftime("%Y-%m-%d")


def load_env(path: Path = ROOT / ".env") -> None:
    """簡易 .env ローダー（既に設定済みの環境変数は上書きしない）"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def load_config(path: Path = ROOT / "config.json") -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


BUNDLE_TITLE = "日用品や食品をまとめて注文でき、まとめて届く店です。送料の条件は店ごとに確認してください"
_bundle_shops: set | None = None


def shop_html(name: str) -> str:
    """店名（エスケープ済み）。config の bundle_shops（完全一致）の店には「まとめて届く日用品の店」の印を付ける"""
    global _bundle_shops
    if _bundle_shops is None:
        _bundle_shops = set(load_config().get("bundle_shops", []))
    s = html.escape(name or "")
    if name in _bundle_shops:
        s += f'<span class="bundle" title="{BUNDLE_TITLE}">まとめて届く日用品の店</span>'
    return s

def rakuten_link(conf, kw: str, cls: str, label: str) -> str:
    """楽天市場の検索結果へのリンク（もしもアフィリエイト経由）。楽天の価格は記録していないので、価格は書かない。
    config の site.moshimo_rakuten_id が無ければ空文字"""
    aid = conf["site"].get("moshimo_rakuten_id")
    kw = " ".join((kw or "").replace("/", " ").split())
    if not aid or not kw:
        return ""
    to = "https://search.rakuten.co.jp/search/mall/" + urllib.parse.quote(kw, safe="") + "/"
    url = "https://af.moshimo.com/af/c/click?" + urllib.parse.urlencode(
        {"a_id": aid, "p_id": 54, "pc_id": 54, "pl_id": 616, "url": to})
    return (f'<a class="{cls}" href="{html.escape(url)}" target="_blank" rel="nofollow sponsored noopener" '
            f'referrerpolicy="no-referrer-when-downgrade" attributionsrc>{html.escape(label)} ›</a>')


def rakuten_impression(conf, body: str) -> str:
    """楽天へのリンクがあるページに 1 つだけ置く、もしもアフィリエイトの表示計測タグ"""
    if "af.moshimo.com/af/c/click" not in body:
        return ""
    return (f'<img src="https://i.moshimo.com/af/i/impression?a_id={html.escape(str(conf["site"]["moshimo_rakuten_id"]))}'
            '&amp;p_id=54&amp;pc_id=54&amp;pl_id=616" width="1" height="1" style="border:none" alt="" loading="lazy">')
