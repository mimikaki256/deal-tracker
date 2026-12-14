# deal-tracker

SSD・microSD・モバイルバッテリーの価格を楽天APIから定期取得し、
**値下がりを検知 → X に投稿 → 価格比較ブログを自動生成** する仕組み。
Python 3.12 標準ライブラリのみ（pip install 不要）。

## ローカルで試す

```powershell
python run.py all --dummy     # ダミーデータで一通り（APIキー不要）
python run.py all             # 本番（.env の楽天IDを使用）
python -m http.server 8765 --directory site   # → http://localhost:8765
```

- X 投稿は `X_POST_ENABLED=1` のときだけ実行。普段は `data/x_posts.log` に文面が出るだけ。
- 価格履歴は `data/prices.db`（SQLite）に日ごとの最安値として蓄積。

## 価格データ（data/prices.db）

価格 DB は git では管理せず、GitHub Releases のタグ `data` に置いている（リポジトリの履歴が膨らむのを防ぐため）。
ワークフローが毎回 `prices.db` をダウンロード → 取得・生成 → 壊れていない・行数が減っていないことを確かめて上書きアップロードする。
`prices-YYYYMMDD.db` は日ごとのバックアップ（直近14日分）。2026-12-11 以前の DB は git の履歴に残っている。

ローカルで最新の DB を使うとき（`gh` にログイン済みであること）：

```powershell
gh release download data -p prices.db -D data --clobber --repo mimikaki256/deal-tracker
```

- `data/prices.db` は `git pull` では更新されない。生成や確認の前に上のコマンドで取り直す。
- 試しの取得・生成は DB のコピーで行い、ローカルの DB をリリースへアップロードしない（アップロードはワークフローだけが行う）。
- 特定の日の DB が必要なら `-p prices-20261211.db` のように日付つきのものを取る。

## 仕組み

| ファイル | 役割 |
|---|---|
| `config.json` | 検索ワード・除外ワード・値下がり判定の閾値・投稿上限 |
| `dealtracker/rakuten.py` | 楽天市場 商品検索API |
| `dealtracker/specs.py` | 商品名から容量/mAh/出力/速度を抽出、無関係な商品を除外 |
| `dealtracker/deals.py` | 値下がり判定（30日最安を更新 かつ 中央値比 -12% 以上 など） |
| `dealtracker/xpost.py` | X 投稿文の作成と投稿（OAuth 1.0a） |
| `dealtracker/site.py` | 静的サイト生成（比較表・価格推移グラフ・値下がり履歴） |

値下がり判定は **最低7日分の履歴が貯まってから** 動き始めます。

## GitHub で自動運用

1. GitHub にリポジトリを作って push（`.env` は入らない設定済み）
2. Settings → Pages → Source を **GitHub Actions** に
3. Settings → Secrets and variables → Actions
   - Secrets: `RAKUTEN_APP_ID`, `RAKUTEN_AFFILIATE_ID`（X を使うなら `X_API_KEY` ほか3つ）
   - Variables: X 投稿を始めるときに `X_POST_ENABLED` = `1`
4. 3時間ごとに自動実行（Actions タブから手動実行も可）
5. 公開URLが決まったら `config.json` の `site.base_url` に設定（sitemap 生成用）

## 運用上の注意

- 投稿・ページには PR 表記を必ず残す（ステマ規制）
- 「使ってみた」系の体験談は書かない（実際に使っていないため）
- X のプロフィールで自動化アカウントのラベルを設定し、「楽天アフィリエイト利用」を明記する
- Amazon はアソシエイトで売上実績ができ PA-API が使えるようになってから追加する
