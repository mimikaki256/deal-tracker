"""共通: パス・設定・環境変数・日時"""
import html
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SITE_DIR = ROOT / "site"
JST = timezone(timedelta(hours=9))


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
