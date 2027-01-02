"""生成結果の確認（BACKLOG S3 (d)）。本物の data/prices.db は書き換えない（毎回コピーを使う）。

  python scripts/site_check.py diff [--rev HEAD] [--db data/prices.db] [--out <dir>] [--show 40]
      比較元（--rev のコミット。既定は HEAD）と今の作業ツリーで、同じ DB のコピー・同じ日付と更新時刻を使って
      サイトを生成し、増えたページ・消えたページ・中身が変わったページを出す。変わったページは、行の差分を
      --show 行まで表示する。比較元は一時的な git worktree で生成し、終わったら片付ける。
      続けて、今の作業ツリーで生成した側のリンク切れも確認する。
      ※ 今の作業ツリー側の生成は site/ に書く（ふだんの `python run.py build` と同じ。site/ は git 管理外）

  python scripts/site_check.py links [<dir>] [--pages <glob> ...] [--also <dir>]
      生成済みのサイト（既定 site/）の全 HTML の内部リンク（href・src）と sitemap.xml の URL が、
      実在するファイルを指しているかを確かめる。見つからないものを、リンク元のページ（最大 3 件）つきで出す。
      --pages（サイトのフォルダからの相対の glob。複数可。例 "c/kometouban/**/*.html"）を付けると、それに当たるページから
      出るリンクだけを見る（sitemap.xml は見ない）。--also（例 C:/tools/deal-tracker/site）を付けると、<dir> に無い
      リンク先はそのフォルダにあれば切れとしない。部分的に生成したサイト（fetch --catalog の後の確認など）で、
      生成していない既存ページへのリンクが全部切れと出るのを避ける
      --pages なしのときは、被リンクの少ないページの数（inlinks の要約）も出す

  python scripts/site_check.py inlinks [<dir>] [--show 40] [--tsv <file>]
      検索に出すページ（noindex 以外）ごとに、ほかのページからの内部リンクの数（リンク元のページの数。同じページからの
      複数のリンクは 1 と数え、自分自身・sitemap.xml からは数えない）を数え、被リンクが 0 本・1 本のページを
      ページの種類（カタログ一覧・カテゴリ・その他・カタログ内・商品）と最上位のフォルダごとに出す（お知らせだけ。誤りには数えない）。
      --tsv で全ページの一覧（種類・パス・被リンク数・リンク元の例）を書き出す

  python scripts/site_check.py alcohol [<dir>]
      お酒のカタログの確認。(1) catalogs/*.json で section が "sake" なのに "alcohol": true が無いもの、またはその逆。
      (2) 印のあるカタログの生成済みの一覧・商品ページ（<dir>/<カタログの dir>/ の全 HTML）に、20 歳未満の飲酒と
      飲酒運転の注意書きが無いもの。(3) お酒の中分類と種類ごとのページ（<dir>/daily/sake/ の全 HTML）も同じ。
      diff と links（--pages なし）のときも、いっしょに確かめる

  python scripts/site_check.py titles [<dir>] [--before <dir>] [--tsv <file>] [--show 40]
      検索に出すページ（noindex 以外）の title と description を、ページの種類（カタログ一覧・カテゴリ・商品・その他）ごとに
      数え、title が 25 字未満・48 字超、description が 50 字未満・120 字超のものを出す（サイト名「 | プライスログ」は数えない）。
      --before（例 C:/tools/deal-tracker/site）を付けると、同じページで title・description が変わったものを並べる。
      --tsv で全ページの一覧（種類・パス・字数・title・description）を書き出す

  python scripts/site_check.py ld [<dir>] [--show 40]
      全 HTML の構造化データ（JSON-LD）だけを点検し、誤りを種類ごとに数える：読めない JSON・ItemList のリンク先が無い／
      noindex／正規の形でない・順位の飛びや重複・件数の不一致・BreadcrumbList の最後の段がそのページでない・表示のパンくずとの違い・
      評価／レビュー付き・お酒のページへのリンクやお酒のページの ItemList（お酒は注意書きのあるお酒のページだけで見せる）

  links（--pages なし）と diff のときは、検索向けの確認（HTML が 1.8MB 以下・canonical・構造化データの書式と中身・title の重なり）もする

終了コード：リンク切れ・お酒のカタログの誤り・検索向けの誤りがあれば 1、無ければ 0。
"""
import argparse
import concurrent.futures
import difflib
import functools
import html
import html.parser
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8")

# 各ツリーの中で実行する生成スクリプト（そのツリーの dealtracker を使う）
BUILD_SNIPPET = """
import sys
sys.path.insert(0, '.')
from dealtracker import db as dbm, site
from dealtracker.common import load_config
con = dbm.connect(__import__('pathlib').Path(sys.argv[1]))
n = site.build(con, load_config(), sys.argv[2], sys.argv[3])
print(n)
"""


def _git(*args, cwd=ROOT) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout.strip()


def _build(tree: Path, db: Path, work: Path, today: str, updated: str, label: str) -> Path:
    """tree で site/ を生成し、work/label にコピーして返す（DB は毎回コピー）"""
    dbcopy = work / f"{label}.db"
    shutil.copy2(db, dbcopy)
    r = subprocess.run([sys.executable, "-c", BUILD_SNIPPET, str(dbcopy), today, updated], cwd=tree,
                       capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if r.returncode != 0:
        print(r.stdout, r.stderr, sep="\n")
        raise SystemExit(f"{label} の生成に失敗しました")
    out = work / label
    if out.exists():  # 同じ --out を 2 回使ったとき：前回この関数が作ったコピーだけを作り直す
        shutil.rmtree(out)
    shutil.copytree(tree / "site", out)
    print(f"{label}: 商品ページ {r.stdout.strip().splitlines()[-1]} 件 → {out}")
    return out


# Windows ではファイルを開くたびに 0.1 秒ほどかかる（ウイルス対策の検査など）ことがあり、全ページ（約 1 万）を
# 1 つずつ開くと titles・inlinks が 20 分を超えた。開くのは 1 ページ 1 回にし、スレッドで並べて開く
_POOL = 16
_NOINDEX: dict = {}  # ページのファイル → noindex か（check_links で本文を読んだときに覚えておき、読み直さない）


def _pmap(fn, items):
    """fn を items に並べて実行し、items の順に結果を返す（ファイルを開く待ち時間を重ねる）"""
    with concurrent.futures.ThreadPoolExecutor(_POOL) as ex:
        return list(ex.map(fn, items))


def _read_ahead(pages: list[Path], ahead: int = 64):
    """(ページ, 中身のバイト列) をページの順に返す。先の ahead 件をスレッドで読んでおく（全部は持たない）"""
    with concurrent.futures.ThreadPoolExecutor(_POOL) as ex:
        futs = [ex.submit(p.read_bytes) for p in pages[:ahead]]
        for i, p in enumerate(pages):
            if i + ahead < len(pages):
                futs.append(ex.submit(pages[i + ahead].read_bytes))
            yield p, futs[i].result()
            futs[i] = None


@functools.lru_cache(maxsize=None)
def _all_files(site: Path) -> frozenset:
    """サイトのフォルダの全ファイル（相対・/ 区切り）。リンク先の有無を 1 件ずつ stat せずに確かめるため"""
    out = []
    stack = [(str(site), "")]
    while stack:
        d, pre = stack.pop()
        with os.scandir(d) as it:
            for x in it:
                if x.is_dir():
                    stack.append((x.path, pre + x.name + "/"))
                elif x.is_file():
                    out.append(pre + x.name)
    return frozenset(out)


def _html_pages(site: Path) -> list[Path]:
    """sorted(site.rglob("*.html")) と同じ並び（Path の比較で並べる）"""
    return sorted(site / r for r in _all_files(site) if r.lower().endswith(".html"))


def _files(d: Path) -> dict[str, Path]:
    return {p.relative_to(d).as_posix(): p for p in d.rglob("*") if p.is_file()}


def diff_dirs(a: Path, b: Path, show: int) -> None:
    fa, fb = _files(a), _files(b)
    added = sorted(set(fb) - set(fa))
    removed = sorted(set(fa) - set(fb))
    changed = [k for k in sorted(set(fa) & set(fb)) if fa[k].read_bytes() != fb[k].read_bytes()]
    print(f"\n== 差分：ファイル {len(fa)} → {len(fb)}（増 {len(added)}・減 {len(removed)}・変更 {len(changed)}）")
    for title, lst in (("増えた", added), ("消えた", removed), ("変わった", changed)):
        if lst:
            print(f"-- {title}ページ（{len(lst)}）")
            for k in lst[:50]:
                print("  ", k)
            if len(lst) > 50:
                print(f"   …ほか {len(lst) - 50} 件")
    left = show
    for k in changed:
        if left <= 0:
            print("（差分の表示は --show 行までで省略）")
            break
        try:
            # 1 行が長い HTML なので、タグの区切り（>）ごとに行を分けてから比べる
            la = fa[k].read_text(encoding="utf-8").replace(">", ">\n").splitlines()
            lb = fb[k].read_text(encoding="utf-8").replace(">", ">\n").splitlines()
        except UnicodeDecodeError:
            continue
        lines = [ln for ln in difflib.unified_diff(la, lb, k, k, n=0, lineterm="")]
        print(f"\n## {k}")
        for ln in lines[: left]:
            print(ln if len(ln) <= 300 else ln[:300] + " …")
        left -= len(lines)


class _Links(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls: list[str] = []

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k in ("href", "src") and v:
                self.urls.append(v)


_SKIP = re.compile(r"(<(script|style)\b[^>]*>).*?</\2>|<!--.*?-->", re.S | re.I)
_ATTR = re.compile(r"""\s(?:href|src)=(?:"([^"]*)"|'([^']*)')""")


def _hrefs(text: str) -> list[str]:
    """_Links と同じ結果（href・src の値。script・style の中身とコメントは見ない）を正規表現で速く取る。
    生成ページ 300 件（無作為）で _Links と全件一致を確かめた（2026-12-22）"""
    body = _SKIP.sub(lambda m: m.group(1) or "", text)
    return [html.unescape(a or b) for tag in re.findall(r"<[a-zA-Z][^<>]*>", body) for a, b in _ATTR.findall(tag) if a or b]


@functools.lru_cache(maxsize=None)  # 同じリンク先が何万回も出るので、ファイルの有無の確認を覚えておく
def _target(site: Path, path: str) -> bool:
    path = urllib.parse.unquote(path)
    files, rel = _all_files(site), path.lstrip("/")
    if (rel + "index.html" if not rel or rel.endswith("/") else rel) in files or rel + "/index.html" in files:
        return True  # 一覧にあれば実在する。無いとき（大文字小文字・"./" など）だけ下で確かめる
    p = site / path.lstrip("/")
    if path.endswith("/"):
        return (p / "index.html").is_file()
    return p.is_file() or (p / "index.html").is_file()


@functools.lru_cache(maxsize=None)
def _page_file(site: Path, path: str) -> str:
    """内部リンクの行き先（/ から始まるパス）を、実在するページのファイル（サイトのフォルダからの相対）にする。無ければ """""
    path = urllib.parse.unquote(path).lstrip("/")
    files = _all_files(site)
    if not path or path.endswith("/"):
        path += "index.html"
    elif path in files:
        return path if path.endswith(".html") else ""
    elif not (site / path).is_file():
        path += "/index.html"
    return path if path.endswith(".html") and (path in files or (site / path).is_file()) else ""


def check_links(site: Path, base_url: str, only: list[str] | None = None, also: Path | None = None,
                inbound: dict | None = None) -> int:
    """inbound を渡すと、ページのファイル → そのページへリンクしているほかのページ（/ から始まるパス）の集合を入れる"""
    broken: dict[str, list[str]] = {}
    if only:  # 指定した glob に当たるページから出るリンクだけ
        pages = sorted({p for g in only for p in site.glob(g) if p.suffix == ".html" and p.is_file()})
        if not pages:
            print(f"--pages に当たる HTML がありません: {', '.join(only)}")
            return 1
    else:
        pages = _html_pages(site)

    def read(page: Path) -> list[str]:
        text = page.read_text(encoding="utf-8")
        _NOINDEX[page] = 'name="robots" content="noindex' in text.split("</head>", 1)[0]
        return _hrefs(text)

    nlinks = 0
    for page, hrefs in zip(pages, _pmap(read, pages)):
        rel = "/" + page.relative_to(site).as_posix()
        for u in hrefs:
            if u.startswith(base_url):
                u = u[len(base_url):] or "/"
            sp = urllib.parse.urlsplit(u)
            if sp.scheme or sp.netloc or not sp.path:  # 外部・mailto・"#…" だけのリンク
                continue
            path = sp.path if sp.path.startswith("/") else urllib.parse.urljoin(rel, sp.path)
            nlinks += 1
            if not _target(site, path) and not (also and _target(also, path)):
                broken.setdefault(path, []).append(rel)
            elif inbound is not None and (key := _page_file(site, path)) and "/" + key != rel:
                inbound.setdefault(key, set()).add(rel)
    sm = site / "sitemap.xml"
    nsm = 0
    if sm.is_file() and not only:
        for loc in re.findall(r"<loc>([^<]+)</loc>", sm.read_text(encoding="utf-8")):
            nsm += 1
            path = loc[len(base_url):] if loc.startswith(base_url) else None
            if path is None or not _target(site, path or "/"):
                broken.setdefault(path or loc, []).append("/sitemap.xml")
    print(f"\n== リンク確認：{site}（HTML {len(pages)} ページ・内部リンク {nlinks}・サイトマップ {nsm} URL）")
    if not broken:
        print("リンク切れ 0")
        return 0
    print(f"リンク切れ {len(broken)} 件")
    for path, srcs in sorted(broken.items()):
        print(f"  {path}  ← {', '.join(sorted(set(srcs))[:3])}{' …' if len(set(srcs)) > 3 else ''}")
    return 1


def _catalog_tops() -> set:
    cats = set()
    for f in (ROOT / "catalogs").glob("*.json"):
        try:
            cats.add(json.loads(f.read_text(encoding="utf-8")).get("dir", f.stem).strip("/").split("/")[0])
        except ValueError:
            pass
    return cats


def check_inlinks(site: Path, inbound: dict, show: int = 40, tsv: str | None = None) -> int:
    """検索に出すページの被リンク数（リンク元のページの数）を数え、0 本・1 本のページを種類・フォルダごとに出す"""
    cats = _catalog_tops()
    rows = []
    pages = _html_pages(site)
    for p, ni in zip(pages, _pmap(_is_noindex, pages)):
        rel = p.relative_to(site).as_posix()
        if p.name == "404.html" or p.name.startswith("google") or ni:
            continue
        rows.append((_kind(rel, cats), rel, sorted(inbound.get(rel, ()))))
    stats: dict = {}
    tops: dict = {}
    for k, rel, src in rows:
        s = stats.setdefault(k, [0, 0, 0])
        s[0] += 1
        if len(src) <= 1:
            s[1 + len(src)] += 1
            tops.setdefault((k, rel.split("/", 1)[0] + "/" if "/" in rel else "（直下）"), []).append((rel, src))
    print(f"\n== 被リンク数：検索に出す {len(rows)} ページ（ほかのページからのリンク元の数。お知らせだけ）")
    for k, (n, z, o) in sorted(stats.items()):
        print(f"  {k}：{n} ページ　被リンク 0 本 {z}・1 本 {o}")
    order = {"カタログ一覧": 0, "カテゴリ・その他": 1, "カタログ内": 2, "商品": 3}
    groups = sorted(tops.items(), key=lambda kv: (order.get(kv[0][0], 9), -len(kv[1])))
    if groups:
        print("  被リンク 0〜1 本のページ（種類・最上位のフォルダごと。例は 0 本を先に）：")
    for (k, top), lst in groups[:show]:
        lst.sort(key=lambda r: (len(r[1]), r[0]))
        z = sum(1 for _, src in lst if not src)
        ex = "、".join(f"/{r}" + (f"←{src[0]}" if src else "") for r, src in lst[:3])
        print(f"   [{k}] {top}：{len(lst)}（0 本 {z}）　{ex}")
    if len(groups) > show:
        print(f"   …ほか {len(groups) - show} 組")
    if tsv:
        Path(tsv).write_text("".join(f"{k}\t/{rel}\t{len(src)}\t{' '.join(src[:3])}\n" for k, rel, src in rows), encoding="utf-8")
    return 0


SAKE_SECTION = "sake"
SAKE_NOTES = ("お酒は20歳になってから。20歳未満の方の飲酒は法律で禁止されています。", "飲酒運転は絶対にやめましょう。")


def _visible_text(page: str) -> str:
    """HTML の本文の文字だけ（head・script・style・コメント・タグ・空白を除く）。注意書きが本当に表示される場所にあるかを見る"""
    page = re.sub(r"<!--.*?-->|<(head|script|style|template)\b.*?</\1>", "", page, flags=re.S | re.I)
    return re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", page)))


MAX_HTML = 1_800_000  # Google 検索が読むのは HTML の先頭 2MB まで（圧縮前）。余裕を見て 1.8MB


def _ld_errors(site: Path, base_url: str, rel: str, text: str, noindex: set) -> tuple[list, list]:
    """1 ページの構造化データの中身の誤りと、そのページにある種類（@type）を返す。
    パンくず：表示の段の名前・リンク先と一致し、最後の段がそのページの正規の URL か。
    一覧（ItemList）：順位が 1 からの連番・件数が合う・重複なし・リンク先が実在し noindex でない。
    ほか：サイト内の URL が実在するページの正規の形か、評価・レビューが入っていないか"""
    errs, types = [], []
    here = f"{base_url}/" + re.sub(r"index\.html$", "", rel)

    def bad(u: str) -> str:
        if not u.startswith(f"{base_url}/"):
            return "サイト外の URL"
        path = u[len(base_url) + 1:]
        if "#" in path or "?" in path or path.endswith("index.html"):
            return "正規の形でない"
        key = path + "index.html" if not path or path.endswith("/") else path
        return "" if key in _all_files(site) or (site / path / "index.html" if not path or path.endswith("/") else site / path).is_file() else "ページが無い"

    nav = re.search(r'<nav class="crumb"[^>]*>(.*?)</nav>', text, flags=re.S)
    crumbs = []
    for m in re.findall(r'<script type="application/ld\+json">(.*?)</script>', text, flags=re.S):
        try:
            d = json.loads(m)
        except ValueError as x:
            errs.append(f"/{rel}：構造化データが読めない（{x}）")
            continue
        t = d.get("@type", "")
        types.append(t)
        if d.get("@context") != "https://schema.org":
            errs.append(f"/{rel}：{t} の @context が違う")
        if re.search(r'"(?:aggregateRating|review|ratingValue)"', m):
            errs.append(f"/{rel}：{t} に評価・レビューがある")
        if t not in ("BreadcrumbList", "ItemList"):
            continue
        els = d.get("itemListElement", [])
        if [x.get("position") for x in els] != list(range(1, len(els) + 1)) or any(x.get("@type") != "ListItem" or not x.get("name") for x in els):
            errs.append(f"/{rel}：{t} の順位・名前が正しくない")
        urls = [x.get("item" if t == "BreadcrumbList" else "url", "") for x in els]
        errs += [f"/{rel}：{t} の {u} が{w}" for u in urls if (w := bad(u))]
        if t == "BreadcrumbList":
            crumbs.append([(x.get("name"), u) for x, u in zip(els, urls)])
        else:
            if d.get("numberOfItems") != len(els) or len(set(urls)) != len(urls):
                errs.append(f"/{rel}：ItemList の件数が合わないか、同じ URL が重なっている")
            errs += [f"/{rel}：ItemList の {u} が noindex のページ" for u in urls if u in noindex]
    if nav:
        seen = [(html.unescape(n), urllib.parse.urljoin(here, html.unescape(h))) for h, n in re.findall(r'<a href="([^"]*)">(.*?)</a>', nav.group(1), flags=re.S)]
        seen += [(html.unescape(n), here) for n in re.findall(r'<span aria-current="page">(.*?)</span>', nav.group(1), flags=re.S)]
        if crumbs != [seen]:
            errs.append(f"/{rel}：パンくずの表示と BreadcrumbList が違う（表示 {seen}／構造化データ {crumbs}）")
    elif crumbs:
        errs.append(f"/{rel}：パンくずの表示が無いのに BreadcrumbList がある")
    return errs, types


def check_seo(site: Path, base_url: str, show_dups: int = 40) -> int:
    """検索向けの確認（BACKLOG 0seo）：ページの重さ・canonical・title の重なり・構造化データの書式"""
    errors, titles, heavy, kinds = [], {}, [], {}
    is_alc, nld_err = _alc_test(), 0
    pages = [p for p in _html_pages(site) if p.name != "404.html" and not p.name.startswith("google")]
    noindex = {f"{base_url}/" + re.sub(r"index\.html$", "", p.relative_to(site).as_posix()) for p, ni in zip(pages, _pmap(_is_noindex, pages))
               if ni}
    for p, raw in _read_ahead(pages):
        rel = p.relative_to(site).as_posix()
        heavy.append((len(raw), rel))
        if len(raw) > MAX_HTML:
            errors.append(f"/{rel}：{len(raw):,} バイトで重すぎる（上限 {MAX_HTML:,}）")
        head = raw.decode("utf-8").split("</head>", 1)[0]
        can = re.findall(r'<link rel="canonical" href="([^"]*)">', head)
        want = f"{base_url}/" + re.sub(r"index\.html$", "", rel)
        if can != [want]:
            errors.append(f"/{rel}：canonical が違う（{can}）")
        text = raw.decode("utf-8")
        ld_errs, found = _ld_errors(site, base_url, rel, text, noindex)
        errors += ld_errs
        # ld（check_ld）と同じ点検：本文は読んだものを使い回す（links で ld の誤り件数も出す）
        e2, _ = _ld_extra(base_url, rel, re.findall(r'<script type="application/ld\+json">(.*?)</script>', text, flags=re.S), is_alc)
        errors += e2
        nld_err += len(ld_errs) + len(e2)
        for t in found:
            kinds[t] = kinds.get(t, 0) + 1
        if 'name="robots" content="noindex' not in head:
            titles.setdefault("".join(re.findall(r"<title>(.*?)</title>", head)), []).append(rel)
    dup = {t: v for t, v in titles.items() if len(v) > 1}
    print(f"\n== 検索向けの確認：{len(pages)} ページ。重い順：" + "、".join(f"/{r}（{n / 1e6:.2f}MB）" for n, r in sorted(heavy, reverse=True)[:3]))
    print(f"title が同じページの組 {len(dup)}（お知らせだけ。誤りには数えない）" + "".join(f"\n   {t} ← {', '.join(v[:3])}" for t, v in list(dup.items())[:show_dups]))
    print("構造化データ（ページ数）：" + "、".join(f"{t} {n}" for t, n in sorted(kinds.items())))
    print(f"構造化データの誤り（ld と同じ点検） {nld_err} 件")
    print(f"検索向けの誤り {len(errors)} 件" if errors else "検索向けの誤り 0")
    for x in errors[:20]:
        print("  ", x)
    return 1 if errors else 0


TITLE_MIN, TITLE_MAX, DESC_MIN, DESC_MAX = 25, 48, 50, 120


def _read_head(p: Path) -> str:
    """ファイルの </head> より前だけを読む（全体を読むと遅いため。read_text と同じく改行は LF にそろえる）"""
    buf = b""
    with p.open("rb") as f:
        while True:
            chunk = f.read(65536)
            buf += chunk
            i = buf.find(b"</head>", max(0, len(buf) - len(chunk) - 6))
            if i >= 0:
                buf = buf[:i]
                break
            if not chunk:
                break
    return buf.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def _is_noindex(p: Path) -> bool:
    if p not in _NOINDEX:
        _NOINDEX[p] = 'name="robots" content="noindex' in _read_head(p)
    return _NOINDEX[p]


def _head_texts(p: Path) -> tuple[str, str, bool]:
    head = _read_head(p)
    t = html.unescape("".join(re.findall(r"<title>(.*?)</title>", head, flags=re.S)))
    d = html.unescape("".join(re.findall(r'<meta name="description" content="([^"]*)">', head)))
    return re.sub(r"\s*\|\s*プライスログ$", "", t), d, 'name="robots" content="noindex' in head


def _kind(rel: str, catalog_dirs: set) -> str:
    top = rel.split("/", 1)[0]
    if rel.startswith("item/") or "/item/" in rel:
        return "商品"
    if top in catalog_dirs:
        return "カタログ一覧" if rel == f"{top}/index.html" else "カタログ内"
    return "カテゴリ・その他"


def check_titles(site: Path, before: Path | None, tsv: str | None, show: int) -> int:
    """title・description の長さの一覧と、--before との差分（BACKLOG 0aim の SEO）"""
    cats = _catalog_tops()
    rows = []
    pages = [p for p in _html_pages(site) if not (p.name == "404.html" or p.name.startswith("google"))]
    for p, (t, d, ni) in zip(pages, _pmap(_head_texts, pages)):
        rel = p.relative_to(site).as_posix()
        if not ni:
            rows.append((_kind(rel, cats), rel, t, d))
    stats: dict = {}
    for k, rel, t, d in rows:
        s = stats.setdefault(k, [0, 0, 0, 0, 0])
        s[0] += 1
        s[1] += len(t) < TITLE_MIN
        s[2] += len(t) > TITLE_MAX
        s[3] += len(d) < DESC_MIN
        s[4] += len(d) > DESC_MAX
    print(f"== title・description（検索に出す {len(rows)} ページ。title {TITLE_MIN}〜{TITLE_MAX} 字・description {DESC_MIN}〜{DESC_MAX} 字の外を数える）")
    for k, (n, ts, tl, ds, dl) in sorted(stats.items()):
        print(f"  {k}：{n} ページ　title 短い {ts}・長い {tl}　description 短い {ds}・長い {dl}")
    order = {"カタログ一覧": 0, "カテゴリ・その他": 1, "カタログ内": 2, "商品": 3}
    bad = [r for r in rows if not (TITLE_MIN <= len(r[2]) <= TITLE_MAX and DESC_MIN <= len(r[3]) <= DESC_MAX)]
    for k, rel, t, d in sorted(bad, key=lambda r: order.get(r[0], 9))[:show]:
        print(f"  [{k}] /{rel}　title {len(t)}字「{t}」　description {len(d)}字")
    if tsv:
        Path(tsv).write_text("".join(f"{k}\t/{rel}\t{len(t)}\t{len(d)}\t{t}\t{d}\n" for k, rel, t, d in rows), encoding="utf-8")
    if before:
        changed = []
        for k, rel, t, d in rows:
            q = before / rel
            if q.is_file():
                t0, d0, _ = _head_texts(q)
                if (t0, d0) != (t, d):
                    changed.append((k, rel, t0, t, d0, d))
        print(f"\n== {before} から title・description が変わったページ {len(changed)}")
        for k, rel, t0, t, d0, d in changed[:show]:
            print(f"  [{k}] /{rel}")
            if t0 != t:
                print(f"     title 前 {len(t0)}字「{t0}」\n           後 {len(t)}字「{t}」")
            if d0 != d:
                print(f"     desc  前 {len(d0)}字「{d0}」\n           後 {len(d)}字「{d}」")
    return 0


def check_alcohol(site: Path, catalogs: Path = ROOT / "catalogs") -> int:
    """お酒のカタログの印（section と alcohol）の付け忘れと、生成済みページの注意書きの抜けを確かめる"""
    errors, marked, npages = [], [], 0
    for f in sorted(catalogs.glob("*.json")):
        cat = json.loads(f.read_text(encoding="utf-8"))
        sake, flag = cat.get("section") == SAKE_SECTION, cat.get("alcohol") is True
        if sake and not flag:
            errors.append(f'{f.name}：section が "{SAKE_SECTION}" なのに "alcohol": true が無い')
        elif flag and not sake:
            errors.append(f'{f.name}："alcohol": true なのに section が "{SAKE_SECTION}" でない（{cat.get("section")}）')
        if (sake or flag) and cat.get("enabled"):
            marked.append(cat)
    for cid, d in [(cat["id"], cat["dir"]) for cat in marked] + ([("お酒の中分類・種類ごとのページ", f"daily/{SAKE_SECTION}")] if marked else []):
        pages = sorted((site / d).rglob("*.html"))
        if not pages:
            print(f"  （{cid} は生成済みのページが無いので、注意書きは確かめていない）")
        for p in pages:
            npages += 1
            page = p.read_text(encoding="utf-8")
            text = _visible_text(page)
            missing = [n for n in SAKE_NOTES if n not in text]
            if missing:
                errors.append(f"/{p.relative_to(site).as_posix()}：注意書きが無い（{' / '.join(missing)}）")
    print(f"\n== お酒の確認：印のあるカタログ {len(marked)}・ページ {npages}")
    print(f"お酒の誤り {len(errors)} 件" if errors else "お酒の誤り 0")
    for x in errors:
        print("  ", x)
    return 1 if errors else 0


def check_maker(site: Path, base_url: str) -> int:
    """/maker/ の確認：各ページの title・description の字数と重なり、h1 が 1 つ、構造化データ（BreadcrumbList・ItemList）の中身、
    一覧から全社へのリンク、各社から一覧へのリンク、「同じ種類の商品があるメーカー」のリンクが行き来しているか（片方だけでないか）"""
    root = site / "maker"
    pages = sorted(root.glob("*/index.html"))
    if not (root / "index.html").is_file():
        print("/maker/ がありません")
        return 0
    errs, kinds, titles, descs, peers = [], {}, {}, {}, {}
    noindex = set()
    slugs = {p.parent.name for p in pages}
    for p in [root / "index.html"] + pages:
        rel = p.relative_to(site).as_posix()
        text = p.read_text(encoding="utf-8")
        t, d, ni = _head_texts(p)
        if ni:
            errs.append(f"/{rel}：noindex")
        if not TITLE_MIN <= len(t) <= TITLE_MAX:
            errs.append(f"/{rel}：title が {len(t)} 字（{t}）")
        if not DESC_MIN <= len(d) <= DESC_MAX:
            errs.append(f"/{rel}：description が {len(d)} 字")
        titles.setdefault(t, []).append(rel)
        descs.setdefault(d, []).append(rel)
        h1 = re.findall(r"<h1[^>]*>(.*?)</h1>", text, flags=re.S)
        if len(h1) != 1:
            errs.append(f"/{rel}：h1 が {len(h1)} 個")
        e_, found = _ld_errors(site, base_url, rel, text, noindex)
        errs += e_
        for k in found:
            kinds[k] = kinds.get(k, 0) + 1
        for k in ("BreadcrumbList", "ItemList"):
            # お酒の注意書きのあるメーカー（ニッカなど）は、お酒のシリーズを ItemList に入れないので、2 つ未満だと ItemList が無い
            if k not in found and not (k == "ItemList" and all(n in _visible_text(text) for n in SAKE_NOTES)):
                errs.append(f"/{rel}：{k} が無い")
        if p != root / "index.html":
            if not re.search(r'href="\.\./(?:index\.html)?"', text):
                errs.append(f"/{rel}：一覧（/maker/）へのリンクが無い")
            m = re.search(r'<h2 id="peers">.*?</ul>', text, flags=re.S)
            peers[p.parent.name] = set(re.findall(r'href="\.\./([^/"]+)/(?:index\.html)?"', m.group(0))) if m else set()
            errs += [f"/{rel}：同じ種類のメーカーのリンク先 {s} が無い" for s in peers[p.parent.name] - slugs]
    top = set(re.findall(r'href="([^/".:]+)/(?:index\.html)?"', (root / "index.html").read_text(encoding="utf-8")))
    errs += [f"/maker/：{s} へのリンクが無い" for s in sorted(slugs - top)]
    one_way = sorted((a, b) for a, bs in peers.items() for b in bs if a not in peers.get(b, set()))
    errs += [f"/maker/{a}/ → {b} のリンクはあるが、逆が無い" for a, b in one_way]
    errs += [f"/maker/{a}/：同じ種類の商品があるメーカーが無い" for a, bs in sorted(peers.items()) if not bs]
    dup = [v for v in list(titles.values()) + list(descs.values()) if len(v) > 1]
    errs += [f"title か description が同じ：{', '.join(v)}" for v in dup]
    tl = sorted(len(t) for t in titles)
    dl = sorted(len(d) for d in descs)
    print(f"\n== /maker/ の確認：{len(pages)} 社＋一覧。title {tl[0]}〜{tl[-1]} 字、description {dl[0]}〜{dl[-1]} 字。"
          f"構造化データ（ページ数）：" + "、".join(f"{k} {n}" for k, n in sorted(kinds.items()))
          + f"。同じ種類のメーカーへのリンク 計 {sum(len(v) for v in peers.values())} 本（1 社 {min(len(v) for v in peers.values())}〜{max(len(v) for v in peers.values())} 本）")
    print(f"/maker/ の誤り {len(errs)} 件" if errs else "/maker/ の誤り 0")
    for x in errs[:40]:
        print("  ", x)
    return 1 if errs else 0

_LD_KINDS = [("読めない JSON", "構造化データが読めない"), ("@context の誤り", "@context"), ("評価・レビュー付き", "評価・レビュー"),
             ("順位・名前の誤り", "順位・名前"), ("件数の不一致・URL の重複", "件数が合わない"), ("リンク先が無い", "ページが無い"),
             ("正規の形でない URL", "正規の形でない"), ("サイト外の URL", "サイト外の URL"), ("noindex へのリンク", "noindex のページ"),
             ("パンくずの不一致", "パンくず"), ("お酒", "お酒")]


def _alc_test(catalogs: Path = ROOT / "catalogs"):
    """ページのパス（サイトからの相対）→ お酒のページか"""
    alc_dirs = [f"daily/{SAKE_SECTION}/"] + [json.loads(f.read_text(encoding="utf-8"))["dir"].strip("/") + "/"
                                             for f in sorted(catalogs.glob("*.json"))
                                             if json.loads(f.read_text(encoding="utf-8")).get("alcohol")]
    return lambda path: any(path.startswith(d) for d in alc_dirs)


def _ld_extra(base_url: str, rel: str, blocks: list, is_alc) -> tuple[list, int]:
    """_ld_errors に無い ld の点検（BreadcrumbList の最後の段・お酒のページとの関わり）。(誤り, ItemList の項目数)"""
    errs, nitems = [], 0
    here = f"{base_url}/" + re.sub(r"index\.html$", "", rel)
    for m in blocks:
        try:
            d = json.loads(m)
        except ValueError:
            continue
        t, els = d.get("@type"), d.get("itemListElement", [])
        if t == "BreadcrumbList" and els and els[-1].get("item") != here:
            errs.append(f"/{rel}：BreadcrumbList の最後の段 {els[-1].get('item')} がこのページでない")
        if t == "ItemList":
            nitems += len(els)
            if is_alc(rel):
                errs.append(f"/{rel}：お酒のページに ItemList がある")
            errs += [f"/{rel}：ItemList にお酒のページ {x.get('url')}" for x in els
                     if str(x.get("url", "")).startswith(f"{base_url}/") and is_alc(x["url"][len(base_url) + 1:])]
    return errs, nitems


def check_ld(site: Path, base_url: str, show: int = 40, catalogs: Path = ROOT / "catalogs") -> int:
    """構造化データ（JSON-LD）の全ページ点検（_ld_errors に、BreadcrumbList の最後の段と、お酒のページとの関わりを足して種類ごとに数える）"""
    pages = [p for p in _html_pages(site) if p.name != "404.html" and not p.name.startswith("google")]
    noindex = {f"{base_url}/" + re.sub(r"index\.html$", "", p.relative_to(site).as_posix()) for p, ni in zip(pages, _pmap(_is_noindex, pages))
               if ni}
    is_alc = _alc_test(catalogs)
    errs, kinds, nld, nblocks, nitems = [], {}, 0, 0, 0
    for p, raw in _read_ahead(pages):
        rel = p.relative_to(site).as_posix()
        text = raw.decode("utf-8")
        blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', text, flags=re.S)
        if not blocks:
            continue
        nld += 1
        nblocks += len(blocks)
        e_, found = _ld_errors(site, base_url, rel, text, noindex)
        errs += e_
        for t in found:
            kinds[t] = kinds.get(t, 0) + 1
        e2, ni = _ld_extra(base_url, rel, blocks, is_alc)
        errs += e2
        nitems += ni
    count = {name: sum(1 for x in errs if key in x) for name, key in _LD_KINDS}
    print(f"\n== 構造化データの点検：{len(pages)} ページのうち JSON-LD のあるページ {nld}・ブロック {nblocks}・ItemList の項目 計 {nitems}")
    print("種類（ページ数）：" + "、".join(f"{t} {n}" for t, n in sorted(kinds.items())))
    print(f"誤り {len(errs)} 件" + ("：" + "、".join(f"{k} {n}" for k, n in count.items() if n) if errs else ""))
    for x in errs[:show]:
        print("  ", x)
    return 1 if errs else 0


def _base_url() -> str:
    return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["site"]["base_url"].rstrip("/")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("diff")
    d.add_argument("--rev", default="HEAD")
    d.add_argument("--db", default=str(ROOT / "data" / "prices.db"))
    d.add_argument("--out", help="生成結果を置くフォルダ（既定は一時フォルダ。終わっても消さない）")
    d.add_argument("--today", help="生成に使う日付（既定は DB の最新の記録日）")
    d.add_argument("--show", type=int, default=40)
    lk = sub.add_parser("links")
    lk.add_argument("dir", nargs="?", default=str(ROOT / "site"))
    lk.add_argument("--pages", nargs="+", help="このglob（サイトのフォルダからの相対）に当たるページから出るリンクだけを見る")
    lk.add_argument("--also", help="リンク先が <dir> に無いとき、こちらのフォルダ（既存の site/ など）にあれば切れとしない")
    lk.add_argument("--dups", type=int, default=40, help="title が同じページの組を何組まで出すか（全部見るときは大きな数）")
    ti = sub.add_parser("titles")
    ti.add_argument("dir", nargs="?", default=str(ROOT / "site"))
    ti.add_argument("--before")
    ti.add_argument("--tsv")
    ti.add_argument("--show", type=int, default=40)
    il = sub.add_parser("inlinks")
    il.add_argument("dir", nargs="?", default=str(ROOT / "site"))
    il.add_argument("--show", type=int, default=40, help="被リンク 0〜1 本のページを、種類・フォルダの組で何組まで出すか")
    il.add_argument("--tsv")
    mk = sub.add_parser("maker", help="/maker/ のページの title・description・h1・構造化データ・相互リンクを確かめる")
    mk.add_argument("dir", nargs="?", default=str(ROOT / "site"))
    ld = sub.add_parser("ld", help="構造化データ（JSON-LD）の全ページ点検")
    ld.add_argument("dir", nargs="?", default=str(ROOT / "site"))
    ld.add_argument("--show", type=int, default=40)
    al = sub.add_parser("alcohol")
    al.add_argument("dir", nargs="?", default=str(ROOT / "site"))
    a = ap.parse_args()

    if a.cmd == "titles":
        raise SystemExit(check_titles(Path(a.dir), Path(a.before) if a.before else None, a.tsv, a.show))
    if a.cmd == "alcohol":
        raise SystemExit(check_alcohol(Path(a.dir)))
    base_url = _base_url()
    if a.cmd == "ld":
        raise SystemExit(check_ld(Path(a.dir), base_url, a.show))
    if a.cmd == "maker":
        raise SystemExit(check_maker(Path(a.dir), base_url))
    if a.cmd == "inlinks":
        inbound: dict = {}
        check_links(Path(a.dir), base_url, inbound=inbound)
        raise SystemExit(check_inlinks(Path(a.dir), inbound, a.show, a.tsv))
    if a.cmd == "links":
        inbound = {} if not a.pages else None
        bad = check_links(Path(a.dir), base_url, a.pages, Path(a.also) if a.also else None, inbound)
        if a.pages:
            raise SystemExit(bad)
        check_inlinks(Path(a.dir), inbound, 15)
        raise SystemExit(max(bad, check_alcohol(Path(a.dir)), check_seo(Path(a.dir), _base_url(), a.dups)))

    db = Path(a.db)
    if not db.is_file():
        raise SystemExit(f"DB がありません: {db}")
    today = a.today
    if not today:
        import sqlite3
        c = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        today = (c.execute("SELECT max(substr(last_seen,1,10)) FROM items").fetchone()[0])
        c.close()
    updated = f"{today} 00:00"  # 両方で同じ更新時刻にして、時刻だけの差分を出さない
    work = Path(a.out) if a.out else Path(tempfile.mkdtemp(prefix="site_check_"))
    work.mkdir(parents=True, exist_ok=True)
    rev = _git("rev-parse", "--short", a.rev)
    wt = work / f"wt-{rev}"
    if wt.exists():  # 前回が途中で止まって worktree が残っているとき
        _git("worktree", "remove", "--force", str(wt))
    _git("worktree", "prune")
    _git("worktree", "add", "--detach", str(wt), rev)
    try:
        before = _build(wt, db, work, today, updated, f"before-{rev}")
    finally:
        _git("worktree", "remove", "--force", str(wt))
    after = _build(ROOT, db, work, today, updated, "after")
    diff_dirs(before, after, a.show)
    inbound = {}
    bad = check_links(after, base_url, inbound=inbound)
    check_inlinks(after, inbound, 15)
    raise SystemExit(max(bad, check_alcohol(after), check_seo(after, base_url)))


if __name__ == "__main__":
    main()
