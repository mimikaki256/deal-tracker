"""商品名からスペック（容量・mAh・出力・速度）を抽出し、フィルタする"""
import re
import unicodedata

CAP_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(TB|GB)(?!/s|PS|ps|\s*/\s*s)")
MAH_RE = re.compile(r"(\d{1,3}(?:,\d{3})+|\d{3,6})\s*mAh", re.IGNORECASE)
WATT_RE = re.compile(r"(\d{2,3}(?:\.\d)?)\s*W(?![a-zA-Z])")
WH_RE = re.compile(r"(?<![\d.,])(?<!\d/)(\d{1,2}(?:,\d{3})+|\d{2,5}(?:\.\d+)?)\s*Wh(?![a-zA-Z])", re.IGNORECASE)
# USB 充電器の出力。「65w」のような小文字も読む。前に数字・小数点・「/」・「-」・「+」があるもの（「15-100W」「65W+65W」）は数えない
CHARGER_W_RE = re.compile(r"(?<![\d.,/+\-])(\d{1,3}(?:\.\d)?)\s*W(?![a-zA-Z])", re.IGNORECASE)
SPEED_RE = re.compile(r"(\d{2,5}(?:,\d{3})?)\s*MB\s*/\s*[sS秒]")


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "")


def parse_capacity_gb(name: str) -> float | None:
    """容量(GB)。複数の異なる容量が書かれた商品（バリエーション混在）は None"""
    caps = set()
    for num, unit in CAP_RE.findall(name):
        v = float(num) * (1000 if unit == "TB" else 1)
        if 8 <= v <= 16000:
            caps.add(v)
    if len(caps) != 1:
        return None
    return caps.pop()


def parse_mah(name: str) -> int | None:
    vals = {int(v.replace(",", "")) for v in MAH_RE.findall(name)}
    vals = {v for v in vals if 1000 <= v <= 60000}
    if len(vals) != 1:
        return None
    return vals.pop()


def parse_watts(name: str) -> float | None:
    vals = [float(v) for v in WATT_RE.findall(name)]
    vals = [v for v in vals if 5 <= v <= 300]
    return max(vals) if vals else None


def parse_wh(name: str) -> float | None:
    """電力量(Wh)。ポータブル電源用。異なる Wh が複数書かれた商品（セット・バリエーション混在）は None。mAh から推測はしない"""
    vals = {float(v.replace(",", "")) for v in WH_RE.findall(name)}
    vals = {v for v in vals if 100 <= v <= 10000}
    if len(vals) != 1:
        return None
    return vals.pop()


def parse_charger_w(name: str) -> float | None:
    """USB 充電器の出力(W)。商品名に出てくる W がただ 1 種類のときだけ読む（「20W 30W 65W」「140W/140W/18W」「PD20W QC3.0 18W」
    のような併記・ポート別の表記、「15-100W」「65W+65W」のような範囲・内訳の表記がある商品は読まない）"""
    if re.search(r"\d\s*W\s*[/+\-~〜]", name, re.IGNORECASE):
        return None
    vals = {float(v) for v in CHARGER_W_RE.findall(name)}
    if len(vals) != 1:
        return None
    v = vals.pop()
    return v if 5 <= v <= 300 else None


DISC_COUNT_RE = re.compile(r"(?<![\d.])(\d{1,3})\s*枚")


# 録画用ディスクの種類ごとの (1層の容量GB, 2層の容量GB, 1層を示す語, 2層を示す語)
DISC_MEDIA = {
    "bd": (25.0, 50.0, ("1層", "130分"), ("DL", "2層", "260分", "片面2層")),
    "dvd": (4.7, 8.5, ("1層", "120分"), ("DL", "2層", "215分", "240分", "片面2層")),
}


def parse_discs(name: str, media: str = "bd") -> tuple[float, int] | None:
    """録画用ブルーレイ・DVD の (1枚の容量GB, 枚数)。枚数の表記がただ 1 種類で、1枚の容量（ブルーレイは 25GB・50GB、DVD は 4.7GB・8.5GB、
    または 1層/2層・録画時間・DL の表記）がはっきりしている商品だけ読む。「50+1枚」「50枚×2」「100枚(50枚×2個)」のようなおまけ・まとめ売りの表記や、
    容量の書き方が食い違うものは読まない"""
    sl_gb, dl_gb, sl_words, dl_words = DISC_MEDIA[media]
    up = name.upper()
    if re.search(r"\d\s*枚?\s*[+×xX*]\s*\d|[+×*]\s*\d+\s*枚", name):
        return None
    counts = {int(v) for v in DISC_COUNT_RE.findall(name)}
    if len(counts) != 1:
        return None
    n = counts.pop()
    if not 1 <= n <= 500:
        return None
    gbs = {float(v) for v, u in CAP_RE.findall(name) if u == "GB"}
    dl = any(w in up for w in dl_words)
    sl = any(w in up for w in sl_words)
    if gbs:
        if len(gbs) != 1:
            return None
        gb = gbs.pop()
        if gb not in (sl_gb, dl_gb) or (gb == sl_gb and dl) or (gb == dl_gb and sl):
            return None
    elif dl and not sl:
        gb = dl_gb
    elif sl and not dl:
        gb = sl_gb
    else:
        return None
    return gb, n


CELL_COUNT_RE = re.compile(r"(?<![\d.])(\d{1,3})\s*本")
CELL_SIZES = (("単3", "単三"), ("単4", "単四"))


def parse_cells(name: str) -> tuple[float | None, int] | None:
    """充電池の (1本の容量mAh または None, 本数)。単3・単4 のどちらか一方だけが書かれ、本数の表記がただ 1 種類の商品だけ読む。
    「単3 単4 選べる」のような両方の表記、「4本+4本」「4本×2」のようなまとめ売りは読まない。容量は mAh がただ 1 種類のときだけ（表示用）"""
    if sum(any(w in name for w in ws) for ws in CELL_SIZES) != 1:
        return None
    if re.search(r"\d\s*本?\s*[+×xX*]\s*\d+\s*本|[+×*]\s*\d+\s*本", name):
        return None
    counts = {int(v) for v in CELL_COUNT_RE.findall(name)}
    if len(counts) != 1:
        return None
    n = counts.pop()
    if not 1 <= n <= 100:
        return None
    mahs = {int(v.replace(",", "")) for v in MAH_RE.findall(name)}
    mah = mahs.pop() if len(mahs) == 1 else None
    return (float(mah) if mah and 300 <= mah <= 3500 else None), n


def parse_speed(name: str) -> int | None:
    vals = [int(v.replace(",", "")) for v in SPEED_RE.findall(name)]
    vals = [v for v in vals if 10 <= v <= 15000]
    return max(vals) if vals else None


def name_ok(cat: dict, raw_name: str) -> bool:
    """商品名がカテゴリの must_include_any・exclude の条件に合うか（生成時にも使い、除外語の追加をすぐ反映する）"""
    upper = normalize(raw_name).upper()
    if not any(normalize(w).upper() in upper for w in cat.get("must_include_any", [])):
        return False
    also = cat.get("also_include_any")  # 2 つ目の必須語の組（例：USB 充電器は「充電器」と「USB/Type-C」の両方）
    if also and not any(normalize(w).upper() in upper for w in also):
        return False
    return not any(normalize(w).upper() in upper for w in cat.get("exclude", []))


def extract(cat: dict, raw_name: str) -> dict | None:
    """カテゴリ条件に合えばスペック dict、合わなければ None"""
    name = normalize(raw_name)
    if not name_ok(cat, raw_name):
        return None

    spec = {"capacity_gb": None, "mah": None, "watts": parse_watts(name), "speed": parse_speed(name)}
    if cat["metric"] == "capacity":
        spec["capacity_gb"] = parse_capacity_gb(name)
        if spec["capacity_gb"] is None:
            return None
    elif cat["metric"] == "mah":
        spec["mah"] = parse_mah(name)
        if spec["mah"] is None:
            return None
    elif cat["metric"] == "wh":  # ポータブル電源：「500/600Wh」のような併記は読まない。Wh は capacity_gb 列に入れる（列を増やさないため。表示は metric を見て Wh と書く）
        spec["capacity_gb"] = parse_wh(name)
        if spec["capacity_gb"] is None:
            return None
    elif cat["metric"] == "disc":  # 録画用ブルーレイ・DVD：1枚の容量(GB)を capacity_gb 列、枚数を mah 列に入れる（列を増やさないため）
        d = parse_discs(name, cat.get("disc_media", "bd"))  # 録画用 DVD は "disc_media": "dvd"
        if d is None:
            return None
        spec["capacity_gb"], spec["mah"] = d
        spec["watts"] = spec["speed"] = None
    elif cat["metric"] == "cell":  # 充電池：1本の容量(mAh、無いときは None)を capacity_gb 列、本数を mah 列に入れる（列を増やさないため）
        d = parse_cells(name)
        if d is None:
            return None
        spec["capacity_gb"], spec["mah"] = d
        spec["watts"] = spec["speed"] = None
    elif cat["metric"] == "w":  # USB 充電器：出力(W)の表記が 1 種類だけの商品。W も capacity_gb 列に入れる（watts 列は最大値を読むので使わない）
        spec["capacity_gb"] = parse_charger_w(name)
        if spec["capacity_gb"] is None:
            return None
    return spec


def unit_price(metric: str, price: int, capacity_gb: float | None, mah: int | None) -> float | None:
    """円/GB・円/1000mAh・円/Wh・円/W・円/枚（wh の Wh・w の W は capacity_gb 列、disc の枚数は mah 列に入っている）"""
    if metric in ("disc", "cell"):
        return price / mah if mah else None
    if metric in ("capacity", "wh", "w") and capacity_gb:
        return price / capacity_gb
    if metric == "mah" and mah:
        return price / (mah / 1000)
    return None


def unit_fmt(v: float) -> str:
    """単価の表示：円/GB は 1 桁台なので小数を出す（100 以上は整数）"""
    if v >= 100:
        return f"{v:,.0f}"
    if v >= 10:
        return f"{v:.1f}"
    return f"{v:.2f}"


def capacity_label(capacity_gb: float | None, mah: int | None, metric: str = "") -> str:
    if metric == "wh":
        return f"{capacity_gb:,g}Wh" if capacity_gb else "-"
    if metric == "w":
        return f"{capacity_gb:g}W" if capacity_gb else "-"
    if metric == "disc":
        return f"{capacity_gb:g}GB×{mah:,}枚" if capacity_gb and mah else "-"
    if metric == "cell":
        return (f"{capacity_gb:,.0f}mAh×{mah:,}本" if capacity_gb else f"{mah:,}本") if mah else "-"
    if capacity_gb:
        if capacity_gb >= 1000:
            tb = capacity_gb / 1000
            return f"{tb:g}TB"
        return f"{capacity_gb:g}GB"
    if mah:
        return f"{mah:,}mAh"
    return "-"


def kind(cat: dict, raw_name: str) -> str | None:
    """種類（外付け・M.2 など）を商品名で判定する。cat["kind_rules"] を上から見て、最初に当てはまったものを返す。
    当てはまらない・判定しない（kind: null）ものは None（どの種類の比較にも出さない）"""
    rules = cat.get("kind_rules")
    if not rules:
        return None
    upper = normalize(raw_name).upper()
    for r in rules:
        if any(normalize(w).upper() in upper for w in r["any"]) and not any(normalize(w).upper() in upper for w in r.get("none", [])):
            return r["kind"]
    return None


def kind_name(cat: dict, raw_name: str) -> str:
    """種類の表示名（例：内蔵 M.2 SSD）。種類の無いカテゴリ・判定できない商品は空文字"""
    k = kind(cat, raw_name)
    return next((x["name"] for x in cat.get("kinds", []) if x["id"] == k), "")
