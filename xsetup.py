"""X の初回認証（1回だけ実行）。事前に .env に X_CLIENT_ID / X_CLIENT_SECRET を入れておく。

  python xsetup.py          ブラウザで承認 → トークン保存
  python xsetup.py --genkey 暗号化キー(X_TOKEN_KEY)を生成して表示（要 pip install cryptography）
"""
import sys

from dealtracker import xauth
from dealtracker.common import load_env

sys.stdout.reconfigure(encoding="utf-8")
load_env()

if "--genkey" in sys.argv:
    from cryptography.fernet import Fernet
    print(Fernet.generate_key().decode())
else:
    xauth.authorize_interactive()
