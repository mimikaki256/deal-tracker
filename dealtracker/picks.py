"""選び方ガイドの基準で選んだ候補（BACKLOG 0f）。

表の1行は「1つの店の1つの出品」なので数が多すぎて選べない。そこで分類ごとに、選び方ガイドに書いてある基準から
「条件のセット」をいくつか決め、条件を満たす出品を1GBあたりの単価が安い順に3件まで出す。

- 条件は仕様（容量・インターフェース）だけで決める。おすすめ・人気といった評価はしない。並びは単価だけ。
- 仕様は商品名からの自動判定に頼らない。メーカー公式で規格を確かめた型番だけを許可リスト（MODELS）に入れ、
  「許可リストの型番が商品名にあり、容量が許可リストと一致し、商品名に条件と食い違う記載が無い」出品だけを候補にする。
  公式で確かめられなかった型番は候補に入れない（容量ごとの表には残る）。
- ガイドに無い基準は使わない。
"""
import re
import unicodedata

# 型番（英数字だけ・大文字）→ 公式で確認した仕様。usb_gbps はドライブ側のUSB規格の最大転送速度
MODELS = {
    "ssd": {
        # I-O DATA SSPS-US（「USB 10Gbps（USB 3.2 Gen2）対応のスティックSSD」。2TB は SSPS-US2W）
        "SSPSUS2W": {"cap": 2000, "usb_gbps": 10, "src": "https://www.iodata.jp/product/hdd/ssd/ssps-us/"},
        # KIOXIA EXCERIA PLUS G2 ポータブル（USB 3.2 Gen2・Type-C。型番表に LXD20K/LXD21K）
        "LXD20K001TG8": {"cap": 1000, "usb_gbps": 10, "src": "https://europe.kioxia.com/en-europe/personal/ssd/exceria-plus-g2-portable.html"},
        "LXD21K001TG8": {"cap": 1000, "usb_gbps": 10, "src": "https://europe.kioxia.com/en-europe/personal/ssd/exceria-plus-g2-portable.html"},
        "LXD20K002TG8": {"cap": 2000, "usb_gbps": 10, "src": "https://europe.kioxia.com/en-europe/personal/ssd/exceria-plus-g2-portable.html"},
        "LXD21K002TG8": {"cap": 2000, "usb_gbps": 10, "src": "https://europe.kioxia.com/en-europe/personal/ssd/exceria-plus-g2-portable.html"},
        # Transcend ESD310（「10Gbpsの高速データ転送と最大2TB」・Type-A と Type-C の2コネクタ）。
        # 公式ページに容量別の型番は無いため、型番の末尾（色）は TS1T/TS2T＋ESD310 で判定する
        "TS1TESD310C": {"cap": 1000, "usb_gbps": 10, "src": "https://jp.transcend-info.com/product/portable-ssd/esd310c"},
        "TS1TESD310S": {"cap": 1000, "usb_gbps": 10, "src": "https://jp.transcend-info.com/product/portable-ssd/esd310c"},
        "TS1TESD310P": {"cap": 1000, "usb_gbps": 10, "src": "https://jp.transcend-info.com/product/portable-ssd/esd310c"},
        "TS2TESD310C": {"cap": 2000, "usb_gbps": 10, "src": "https://jp.transcend-info.com/product/portable-ssd/esd310c"},
        # 内蔵 M.2（pcie は PCIe の世代、nand はメモリの種類）。公式の型番表は末尾 N/R（色・流通の違い）で、
        # 店によって末尾 J の表記があるため、末尾を除いた部分で判定する
        # KIOXIA EXCERIA PLUS G3（PCIe Gen4 x4・M.2 2280・BiCS FLASH TLC。1TB/2TB）
        "SSDCK10N4PLG3": {"kind": "m2", "cap": 1000, "pcie": 4, "nand": "TLC", "src": "https://www.kioxia.com/ja-jp/personal/ssd/exceria-plus-g3-nvme-ssd.html"},
        "SSDCK20N4PLG3": {"kind": "m2", "cap": 2000, "pcie": 4, "nand": "TLC", "src": "https://www.kioxia.com/ja-jp/personal/ssd/exceria-plus-g3-nvme-ssd.html"},
        # KIOXIA EXCERIA BASIC（PCIe Gen4 x4・M.2 2280・BiCS FLASH QLC。1TB/2TB）
        "SSDCK10N4B": {"kind": "m2", "cap": 1000, "pcie": 4, "nand": "QLC", "src": "https://www.kioxia.com/ja-jp/personal/ssd/exceria-basic.html"},
        "SSDCK20N4B": {"kind": "m2", "cap": 2000, "pcie": 4, "nand": "QLC", "src": "https://www.kioxia.com/ja-jp/personal/ssd/exceria-basic.html"},
    },
}

GUIDE = "ssd-guide"
# 商品名に書かれていれば USB 10Gbps 以上と食い違う記載（USB 5Gbps 以下）
_SLOW = re.compile(r"GEN\.?\s*1(?!\d)|\(GEN\.?1|5GBPS|USB\s*3\.0|USB\s*2\.0")
# 商品名に書かれていれば PCIe 4.0 と食い違う記載（別の世代・SATA）
_NOT_PCIE4 = re.compile(r"PCIE\s*(?:GEN\s*)?[35](?:\.0)?(?!\d)|GEN\s*[35]\s*[X×]|SATA")

# 分類（カテゴリ, 種類）ごとの条件のセット。why はガイドのどの基準によるかを1行で
SETS = {
    ("ssd", "external"): [
        {"id": "ext-1tb", "title": "1TB の条件に合う最安", "cap": 1000,
         "why": "選び方ガイドの「容量は少し余裕を持つ」「円/GBで比べる」に沿って、容量を1TBに決めて1GBあたりの安さで並べます。",
         "guide": GUIDE, "sec": "3. 容量は「少し余裕」を持つ"},
        {"id": "ext-2tb", "title": "2TB の条件に合う最安", "cap": 2000,
         "why": "同じく容量に余裕を持たせたい人向けに、2TBを1GBあたりの安さで並べます。",
         "guide": GUIDE, "sec": "3. 容量は「少し余裕」を持つ"},
        {"id": "ext-10g", "title": "USB 10Gbps（USB 3.2 Gen2）以上の条件に合う最安", "min_gbps": 10,
         "why": "選び方ガイドのとおり外付けSSDは「接続するUSBの規格で速度が決まる」ため、USB 10Gbps 以上の型番だけから1GBあたりの安さで並べます（容量は問いません）。",
         "guide": GUIDE, "sec": "1. まず「接続の種類」を確認する"},
    ],
    ("ssd", "m2"): [
        {"id": "m2-gen4", "title": "PCIe 4.0 の NVMe の条件に合う最安", "pcie": 4,
         "why": "選び方ガイドの「接続の種類」の表（PCIe 4.0 は最大約7,000MB/s）と「速度は実用上の差を考える」に沿って、大きなファイルをよく扱う人向けに PCIe 4.0 の型番だけから1GBあたりの安さで並べます。",
         "guide": GUIDE, "sec": "1. まず「接続の種類」を確認する"},
        {"id": "m2-tlc", "title": "メモリが TLC の条件に合う最安", "nand": "TLC",
         "why": "選び方ガイドの「頻繁に大量の書き込みをするなら TLC を選ぶと安心」に沿って、メモリの種類が TLC と公式に書かれた型番だけから1GBあたりの安さで並べます。",
         "guide": GUIDE, "sec": "4. 耐久性の目安：TBW とメモリの種類"},
    ],
}

for (_c, _k), _sets in SETS.items():  # セットに種類を持たせ、別の種類の型番（内蔵を外付けの容量の条件など）に当てないようにする
    for _st in _sets:
        _st["kind"] = _k


def _norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", unicodedata.normalize("NFKC", s).upper())


def model_of(cat_id: str, name: str):
    """商品名に許可リストの型番があれば (型番, 仕様) を返す"""
    n = _norm(name)
    for m, spec in MODELS.get(cat_id, {}).items():
        if m in n:
            return m, spec
    return None, None


def match(cat_id: str, st: dict, x: dict):
    """出品 x が条件のセット st を満たせば (型番, 仕様) を返す。満たさなければ None"""
    it = x["it"]
    m, spec = model_of(cat_id, it["name"])
    if not m or not x.get("up") or it["capacity_gb"] != spec["cap"]:
        return None
    if spec.get("kind", "external") != st.get("kind", "external"):
        return None
    if st.get("cap") and spec["cap"] != st["cap"]:
        return None
    name_u = unicodedata.normalize("NFKC", it["name"]).upper()
    if st.get("pcie") and (spec.get("pcie") != st["pcie"] or _NOT_PCIE4.search(name_u)):
        return None
    if st.get("nand") and (spec.get("nand") != st["nand"] or ("QLC" if st["nand"] == "TLC" else "TLC") in name_u):
        return None
    if st.get("min_gbps"):
        if spec.get("usb_gbps", 0) < st["min_gbps"]:
            return None
        if _SLOW.search(unicodedata.normalize("NFKC", it["name"]).upper()):  # 商品名の記載と食い違うものは外す
            return None
    return m, spec


def select(cat_id: str, kind: str, xs: list, n=3) -> list:
    """[(セット, [出品...]), ...]。同じ製品（確認元と容量が同じ型番＝色違いなど）は単価がいちばん安い出品だけ。0件のセットは出さない"""
    out = []
    for st in SETS.get((cat_id, kind), []):
        best: dict = {}
        for x in xs:
            r = match(cat_id, st, x)
            if not r:
                continue
            key = (r[1]["src"], r[1]["cap"])
            if key not in best or x["up"] < best[key]["up"]:
                best[key] = x
        picks = sorted(best.values(), key=lambda x: x["up"])[:n]
        if picks:
            out.append((st, picks))
    return out
