"""用途別ページの定義

商品名とスペック（容量・mAh・W）から、用途に合う商品を機械的に選ぶ。
説明文には、確認済みの一般的な規格・仕様だけを書く（体験談・個別商品の評価は書かない）。
"""
import re

USES = [
    {
        "id": "microsd-dashcam",
        "amazon_kw": "microSD 高耐久 ドライブレコーダー",
        "category": "microsd",
        "short": "ドラレコ用 microSD",
        "title": "ドライブレコーダー向け microSD（高耐久）の最安値",
        "desc": "ドライブレコーダー向けの高耐久microSDを、容量ごとに1TBあたりの価格が安い順に比較できます。",
        "lead": "ドライブレコーダーは、録画と上書きを繰り返すため、カードへの書き込みが非常に多い使い方です。"
                "書き換えに強い「高耐久」をうたうカードを、容量ごとに安い順に並べました。",
        "points": [
            "<b>高耐久（High Endurance）</b>をうたうカードは、連続録画のような書き込みの多い用途を想定しています",
            "ドラレコのメーカーが<b>推奨カードや対応容量</b>を案内している場合は、それを優先してください",
            "カードは消耗品です。<b>定期的なフォーマット</b>と、録画できているかの確認をおすすめします",
        ],
        # 「ドラレコ」は検索対策で商品名に入れているだけのゲーム向けカードも多いため、条件にしない
        "criteria": "商品名に「高耐久」または「Endurance」を含むmicroSD",
        "name_any": ["高耐久", "ENDURANCE"],
        "guide": "microsd-guide", "guide_title": "microSDカードの選び方｜容量・速度クラス・A1/A2の見方",
    },
    {
        "id": "microsd-4k",
        "amazon_kw": "microSDXC V30",
        "category": "microsd",
        "short": "4K動画撮影用 microSD",
        "title": "4K動画撮影向け microSD（V30・U3以上）の最安値",
        "desc": "4K動画の撮影に使われることが多い、V30・U3以上のmicroSDを、1TBあたりの価格が安い順に比較できます。",
        "lead": "アクションカメラやドローンで4K動画を撮るときは、カードの<b>書き込みの最低保証速度</b>が大切です。"
                "V30（ビデオスピードクラス）やU3（UHSスピードクラス）は、どちらも最低30MB/sの書き込みを示します。",
        "points": [
            "<b>V30・U3</b>は、最低30MB/sの書き込み速度を示すマークです",
            "より高いビットレートで撮る機器では、<b>V60・V90</b>が求められることがあります。撮影機器の推奨を確認してください",
            "パッケージの「最大〇〇MB/s」は読み出しの最大値で、書き込みの保証ではありません",
        ],
        "criteria": "商品名に「V30」「V60」「V90」「U3」のいずれかを含むmicroSD",
        "name_regex": r"V30|V60|V90|U3",
        "guide": "microsd-guide", "guide_title": "microSDカードの選び方｜容量・速度クラス・A1/A2の見方",
    },
    {
        "id": "microsd-apps",
        "amazon_kw": "microSDXC A2",
        "category": "microsd",
        "short": "スマホ・ゲーム機用 microSD",
        "title": "スマホ・ゲーム機向け microSD（A1・A2対応）の最安値",
        "desc": "アプリやゲームの保存に向くA1・A2対応のmicroSDを、1TBあたりの価格が安い順に比較できます。",
        "lead": "アプリやゲームをカードに入れて使うなら、<b>A1・A2（アプリケーションパフォーマンスクラス）</b>の表示が目安になります。"
                "小さなデータの読み書きの速さ（ランダムアクセス性能）の最低基準を示すマークです。",
        "points": [
            "<b>A1以上</b>が、アプリやゲームの保存の目安です。A2の性能を生かすには、機器側もA2に対応している必要があります",
            "<b>Nintendo Switch 2</b>でゲームを保存できるのは<b>microSD Expressカードのみ</b>です。このページの多くの商品（通常のmicroSD）は、Switch 2のゲーム保存には使えません",
            "初代Nintendo Switchでは、通常のmicroSDXCカードを使えます",
        ],
        "criteria": "商品名に「A1」または「A2」を含むmicroSD",
        "name_regex": r"(?<![A-Z0-9])A[12](?![0-9])",
        "guide": "microsd-guide", "guide_title": "microSDカードの選び方｜容量・速度クラス・A1/A2の見方",
    },
    {
        "id": "ssd-m2",
        "amazon_kw": "M.2 NVMe SSD",
        "category": "ssd",
        "short": "PC増設用 M.2 SSD",
        "title": "PC増設・換装向け M.2 NVMe SSD の最安値",
        "desc": "パソコンの増設・換装に使うM.2 NVMe SSDを、1TBあたりの価格が安い順に比較できます。",
        "lead": "デスクトップPCやノートPCの内蔵用として使われる、M.2 接続の NVMe SSD を、容量ごとに安い順に並べました。",
        "points": [
            "M.2スロットには<b>SATA接続とNVMe接続</b>があり、形が同じでも使えない場合があります。マザーボードやPCの仕様を確認してください",
            "<b>サイズ（2280など）</b>と、PCIeの世代（3.0／4.0など）も、取り付ける機器に合うか確認してください",
            "高速なモデルほど発熱しやすいため、<b>放熱</b>（ヒートシンクなど）も考えておくと安心です",
        ],
        "criteria": "商品名に「NVMe」または「M.2」を含み、「外付け」「ポータブル」「SATA」を含まないSSD",
        "name_any": ["NVME", "M.2"],
        "name_none": ["外付", "ポータブル", "SATA"],
        "guide": "ssd-guide", "guide_title": "SSDの選び方｜規格・容量・コスパの見方を解説",
    },
    {
        "id": "ssd-portable",
        "amazon_kw": "ポータブルSSD",
        "category": "ssd",
        "short": "持ち運び用 外付けSSD",
        "title": "持ち運び・バックアップ向け 外付けSSD の最安値",
        "desc": "持ち運びやバックアップに使う外付け（ポータブル）SSDを、1TBあたりの価格が安い順に比較できます。",
        "lead": "USBでつなぐ外付けSSDは、データの持ち運びやバックアップに便利です。外付け・ポータブルSSDを、容量ごとに安い順に並べました。",
        "points": [
            "速度は、SSD本体だけでなく、<b>つなぐUSBの規格</b>（パソコン側の端子とケーブル）でも決まります",
            "端子の形（<b>USB Type-C／Type-A</b>）が、使う機器に合うか確認してください",
            "大切なデータは、外付けSSDだけに保存せず、<b>別の場所にもコピー</b>しておくと安心です",
        ],
        "criteria": "商品名に「外付け」または「ポータブル」を含むSSD",
        "name_any": ["外付", "ポータブル"],
        "guide": "ssd-guide", "guide_title": "SSDの選び方｜規格・容量・コスパの見方を解説",
    },
    {
        "id": "battery-compact",
        "amazon_kw": "モバイルバッテリー 10000mAh 小型",
        "category": "battery",
        "short": "毎日持ち歩く小型バッテリー",
        "title": "毎日持ち歩く小型モバイルバッテリー（10,000mAh以下）の最安値",
        "desc": "毎日の持ち歩きに向く10,000mAh以下のモバイルバッテリーを、1000mAhあたりの価格が安い順に比較できます。",
        "lead": "通勤・通学で毎日持ち歩くなら、軽くて小さい<b>10,000mAh以下</b>のモバイルバッテリーが扱いやすい容量です。容量帯ごとに安い順に並べました。",
        "points": [
            "実際にスマホに充電できる量は、表示容量の<b>6〜7割</b>が目安です",
            "スマホを急速充電したいなら、<b>PD（USB Power Delivery）対応</b>と出力（W）を確認してください",
            "<b>PSEマーク</b>の表示がある商品を選んでください",
        ],
        "criteria": "容量が10,000mAh以下のモバイルバッテリー",
        "max_mah": 10000,
        "guide": "battery-guide", "guide_title": "モバイルバッテリーの選び方｜mAh・PD・安全性の見方",
    },
    {
        "id": "battery-laptop",
        "amazon_kw": "モバイルバッテリー PD 65W",
        "category": "battery",
        "short": "ノートPC対応バッテリー",
        "title": "ノートPCも充電できるモバイルバッテリー（出力30W以上）の最安値",
        "desc": "ノートPCやタブレットの充電を考える人向けに、出力30W以上のモバイルバッテリーを比較できます。",
        "lead": "USB Type-C で充電できるノートPCやタブレットに使うなら、<b>出力（W）</b>が大切です。商品名から出力30W以上と読み取れるものを、安い順に並べました。",
        "points": [
            "ノートPCに必要な出力は<b>機種によって異なります</b>。PCの付属充電器の出力やメーカーの仕様を確認してください",
            "<b>PD（USB Power Delivery）対応</b>であること、ケーブルも必要な出力に対応していることを確認してください",
            "出力が足りない場合、充電が遅い、または充電できないことがあります",
        ],
        "criteria": "商品名から読み取れる最大出力が30W以上のモバイルバッテリー",
        "min_watts": 30,
        "guide": "battery-guide", "guide_title": "モバイルバッテリーの選び方｜mAh・PD・安全性の見方",
    },
    {
        "id": "battery-large",
        "amazon_kw": "モバイルバッテリー 20000mAh",
        "category": "battery",
        "short": "大容量・防災用バッテリー",
        "title": "大容量・防災用モバイルバッテリー（20,000mAh以上）の最安値",
        "desc": "旅行や災害への備えに向く20,000mAh以上の大容量モバイルバッテリーを、1000mAhあたりの価格が安い順に比較できます。",
        "lead": "旅行や停電への備えには、<b>20,000mAh以上</b>の大容量タイプが安心です。容量帯ごとに安い順に並べました。",
        "points": [
            "大容量ほど<b>重く</b>なります。持ち歩くか、家に備えるかで選び分けてください",
            "飛行機には<b>預け荷物に入れられず、機内持ち込み</b>が原則です。容量（Wh）の条件は航空会社の案内を確認してください",
            "長期間しまっておくときは、ときどき<b>残量を確認して充電</b>しておくと安心です",
        ],
        "criteria": "容量が20,000mAh以上のモバイルバッテリー",
        "min_mah": 20000,
        "guide": "battery-guide", "guide_title": "モバイルバッテリーの選び方｜mAh・PD・安全性の見方",
    },
]


def use_match(u: dict, it) -> bool:
    """商品 it（items の行）が用途 u の条件に合うか"""
    name = (it["name"] or "").upper()
    if u.get("name_any") and not any(k.upper() in name for k in u["name_any"]):
        return False
    if u.get("name_none") and any(k.upper() in name for k in u["name_none"]):
        return False
    if u.get("name_regex") and not re.search(u["name_regex"], name):
        return False
    mah, watts = it["mah"], it["watts"]
    if "min_mah" in u and not (mah and mah >= u["min_mah"]):
        return False
    if "max_mah" in u and not (mah and mah <= u["max_mah"]):
        return False
    if "min_watts" in u and not (watts and watts >= u["min_watts"]):
        return False
    return True
