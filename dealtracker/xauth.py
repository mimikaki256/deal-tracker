"""X OAuth 2.0 (Authorization Code + PKCE) のユーザー認証とトークン管理

- 初回だけ `python xsetup.py` でブラウザ承認 → トークンを保存
- 以降は実行のたびに refresh_token で更新（更新のたびに新しい refresh_token に置き換わる）
- 保存先: X_TOKEN_KEY があれば暗号化して data/x_token.enc（Git に入れてよい）、
          なければ data/x_token.local.json（Git 管理外・手元専用）
"""
import base64
import hashlib
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

from .common import DATA_DIR, env

AUTH_URL = "https://x.com/i/oauth2/authorize"
TOKEN_URL = "https://api.x.com/2/oauth2/token"
SCOPES = "tweet.read tweet.write users.read offline.access"
REDIRECT = "http://127.0.0.1:8080/callback"
ENC_FILE = DATA_DIR / "x_token.enc"
PLAIN_FILE = DATA_DIR / "x_token.local.json"


# ------------------------------------------------------------ 保存
def _fernet():
    key = env("X_TOKEN_KEY")
    if not key:
        return None
    from cryptography.fernet import Fernet  # pip install cryptography（暗号化保存を使うときだけ）
    return Fernet(key.encode())


def save_tokens(tokens: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    data = json.dumps({"access_token": tokens["access_token"], "refresh_token": tokens["refresh_token"]})
    f = _fernet()
    if f:
        ENC_FILE.write_bytes(f.encrypt(data.encode()))
    else:
        PLAIN_FILE.write_text(data, encoding="utf-8")


def load_tokens() -> dict | None:
    f = _fernet()
    if f and ENC_FILE.exists():
        return json.loads(f.decrypt(ENC_FILE.read_bytes()).decode())
    if not f and PLAIN_FILE.exists():
        return json.loads(PLAIN_FILE.read_text(encoding="utf-8"))
    return None


# ------------------------------------------------------------ トークンAPI
def _basic() -> str:
    cid, sec = env("X_CLIENT_ID"), env("X_CLIENT_SECRET")
    if not cid:
        raise RuntimeError("X_CLIENT_ID が未設定です（OAuth 2.0 の Client ID）")
    if not sec:
        return ""
    return "Basic " + base64.b64encode(f"{cid}:{sec}".encode()).decode()


def _token_request(form: dict) -> dict:
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    auth = _basic()
    if auth:
        headers["Authorization"] = auth
    form = {**form, "client_id": env("X_CLIENT_ID")}
    req = urllib.request.Request(TOKEN_URL, data=urllib.parse.urlencode(form).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"X トークン取得失敗 HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}") from e


def get_access_token() -> str:
    """refresh_token で更新し、新しいトークンを保存して access_token を返す"""
    tokens = load_tokens()
    if not tokens:
        raise RuntimeError("X のトークンがありません。先に `python xsetup.py` を実行してください")
    new = _token_request({"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]})
    save_tokens({"access_token": new["access_token"], "refresh_token": new.get("refresh_token", tokens["refresh_token"])})
    return new["access_token"]


# ------------------------------------------------------------ 初回の承認
def authorize_interactive() -> None:
    import webbrowser
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": env("X_CLIENT_ID"), "redirect_uri": REDIRECT,
        "scope": SCOPES, "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    })
    got: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            got["code"] = (q.get("code") or [""])[0]
            got["state"] = (q.get("state") or [""])[0]
            got["error"] = (q.get("error") or [""])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<h3>承認を受け取りました。このタブを閉じて、ターミナルに戻ってください。</h3>".encode("utf-8"))

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 8080), Handler)
    print("ブラウザで X の承認画面を開きます。開かない場合は次のURLを開いてください:\n" + url + "\n")
    webbrowser.open(url)
    server.handle_request()
    server.server_close()
    if got.get("error") or not got.get("code"):
        raise RuntimeError(f"承認に失敗しました: {got.get('error') or 'code なし'}")
    if got["state"] != state:
        raise RuntimeError("state が一致しません。やり直してください")
    tokens = _token_request({"grant_type": "authorization_code", "code": got["code"],
                             "redirect_uri": REDIRECT, "code_verifier": verifier})
    if "refresh_token" not in tokens:
        raise RuntimeError("refresh_token が返りませんでした（offline.access のスコープを確認）")
    save_tokens(tokens)
    print("トークンを保存しました:", ENC_FILE if env("X_TOKEN_KEY") else PLAIN_FILE)
