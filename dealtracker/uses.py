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
        "title": "ドラレコ用 高耐久microSDの最安値｜1GBあたりで比較",
        "desc": "ドライブレコーダー（ドラレコ）向けの高耐久microSDを、容量ごとに1GBあたりの価格が安い順に比較。推奨カード・対応容量など、選ぶ前の確認点も載せています。",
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
        "title": "4K撮影用 microSD（V30・U3以上）の最安値｜1GBあたり",
        "desc": "アクションカメラやドローンの4K動画撮影に使われることが多い、V30・U3以上のmicroSDを、容量ごとに1GBあたりの価格が安い順に比較できます。",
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
        "desc": "アプリやゲームの保存に向くA1・A2対応のmicroSDを、1GBあたりの価格が安い順に比較できます。",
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
        "kind": "m2",  # 種類ごとのページ（/ssd/m2/）と相互にリンクする
        "amazon_kw": "M.2 NVMe SSD",
        "category": "ssd",
        "short": "PC増設用 M.2 SSD",
        "title": "M.2 NVMe SSDの最安値（PC増設・換装用）｜1GBあたり",
        "desc": "パソコンの増設・換装に使うM.2 NVMe SSDを、容量ごとに1GBあたりの価格が安い順に比較。SATA接続との違い、サイズとPCIeの世代の確認点も載せています。",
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
        "kind": "external",  # 種類ごとのページ（/ssd/external/）と相互にリンクする
        "amazon_kw": "ポータブルSSD",
        "category": "ssd",
        "short": "持ち運び用 外付けSSD",
        "title": "ポータブルSSDの最安値（持ち運び・バックアップ用）｜1GBあたり",
        "desc": "持ち運びやバックアップに使う外付け（ポータブル）SSDを、容量ごとに1GBあたりの価格が安い順に比較。USBの規格・端子の形など、選ぶ前の確認点も載せています。",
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
        "desc": "ノートPCやタブレットの充電を考える人向けに、出力30W以上のモバイルバッテリーを1000mAhあたりの価格が安い順に比較。必要な出力は機種で違うため、選ぶ前の確認点も載せています。",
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
    {
        "id": "hdd-tv",
        "kind": "external",  # 種類ごとのページ（/hdd/external/）と相互にリンクする
        "amazon_kw": "外付けHDD テレビ録画",
        "category": "hdd",
        "short": "テレビ録画用 外付けHDD",
        "title": "テレビ録画用 外付けHDDの最安値｜1GBあたりで比較",
        "desc": "テレビの録画用をうたう外付けHDD（SeeQVault対応を含む）を、容量ごとに1GBあたりの価格が安い順に比較できます。",
        "lead": "テレビやレコーダーにUSBでつないで番組を録画する外付けHDDのうち、商品名で<b>テレビ録画向け</b>をうたうものを、容量ごとに安い順に並べました。",
        "points": [
            "テレビの機種ごとに、<b>使えるHDDの容量や台数</b>が決まっています。テレビのメーカーの<b>動作確認済み機器</b>の案内を確認してください",
            "録画した番組は、原則として<b>録画したテレビ（登録した機器）でしか再生できません</b>。テレビを買い替えると、古い録画は新しいテレビで見られないことがあります",
            "<b>SeeQVault（シーキューボルト）</b>対応のHDDなら、SeeQVault対応の別のテレビ・レコーダーでも再生できます（両方の機器の対応が必要です）",
            # ディスクに残す方法として、録画用ブルーレイの種類別ページへ（/bd/bd-r/・/bd/bd-re/。被リンクが一覧からの 1 本だけだった）
            '録画をディスクに残したいときは、ブルーレイレコーダーなどで<a href="../../bd/bd-r/index.html">BD-R（1回録画用）</a>や<a href="../../bd/bd-re/index.html">BD-RE（くり返し録画用）</a>にダビングする方法もあります。ダビングできるかは、機器と番組（コピー制限）によります',
        ],
        # 「TV録画」をうたう商品だけを選ぶ。ネットワーク型（RECBOX・NAS）と内蔵HDDは除く
        "criteria": "商品名に「TV録画」「TV向け」「TV対応」「テレビ」「録画」「SeeQVault」のいずれかを含み、「内蔵」「ネットワーク」「RECBOX」「NAS」を含まない外付けHDD",
        "name_any": ["TV録画", "TV向け", "TV対応", "テレビ", "録画", "SEEQVAULT"],
        "name_none": ["内蔵", "ネットワーク", "RECBOX", "NAS", "リンクステーション"],
        "guide": "hdd-guide", "guide_title": "外付けHDDの選び方｜テレビ録画・バックアップ、用途別に必要な容量と接続",
    },
    {
        "id": "hdd-portable",
        "kind": "portable",
        "amazon_kw": "ポータブルHDD",
        "category": "hdd",
        "short": "持ち運び用 ポータブルHDD",
        "title": "ポータブルHDDの最安値（持ち運び・バックアップ用）｜1GBあたり",
        "desc": "USBでつなぐ小型のポータブルHDDを、容量ごとに1GBあたりの価格が安い順に比較。給電の方法や端子など、選ぶ前の確認点も載せています。",
        "lead": "ノートPCのバックアップや、データの持ち運びに使う<b>ポータブルHDD</b>（2.5インチの小型の外付けHDD）を、容量ごとに安い順に並べました。",
        "points": [
            "ポータブルHDDの多くは、<b>USBケーブル1本で給電</b>して動きます（電源アダプター不要）。使う機器の端子（Type-C／Type-A）を確認してください",
            "HDDは<b>落下や衝撃、動作中の振動に弱い</b>部品です。持ち歩くなら、耐衝撃をうたうモデルやケースの利用も考えてください",
            "同じ容量なら、1GBあたりはSSDより安いことが多い一方、<b>読み書きの速さや衝撃への強さはSSDが有利</b>です（<a href=\"../ssd-portable/index.html\">持ち運び用 ポータブルSSD</a>も比較できます）",
        ],
        "criteria": "商品名に「ポータブル」を含み、「据え置き」「内蔵」を含まないHDD",
        "name_any": ["ポータブル"],
        "name_none": ["据え置き", "内蔵"],
        "guide": "hdd-guide", "guide_title": "外付けHDDの選び方｜テレビ録画・バックアップ、用途別に必要な容量と接続",
    },
    {
        "id": "hdd-internal",
        "kind": "internal",
        "amazon_kw": "3.5インチ 内蔵HDD",
        "category": "hdd",
        "short": "PC・NAS増設用 内蔵HDD",
        "title": "3.5インチ内蔵HDDの最安値（PC・NAS増設用）｜1GBあたり",
        "desc": "デスクトップPCやNASに取り付ける3.5インチの内蔵HDDを、容量ごとに1GBあたりの価格が安い順に比較できます。",
        "lead": "デスクトップPCやNASに取り付ける<b>3.5インチの内蔵HDD</b>（SATA接続）を、容量ごとに安い順に並べました。外付けケースに入った完成品よりも、1GBあたりが安いことがあります。",
        "points": [
            "取り付けには、PCやNASの<b>空きベイ（3.5インチ）・SATAポート・電源ケーブル</b>が必要です。ノートPCの多くは2.5インチなので、3.5インチは入りません",
            "HDDには、<b>デスクトップPC向け・NAS向け・監視カメラ録画向け</b>など、シリーズごとに想定された用途があります。メーカーの案内で用途に合うシリーズか確認してください",
            "NASに入れる場合は、<b>NASのメーカーの対応ドライブ一覧</b>も確認してください",
        ],
        # 「Seagate製ドライブ内蔵」のような外付けHDDの説明文に引っかからないよう、「内蔵HDD」「3.5インチ内蔵」などの形で判定する
        "criteria": "商品名に「内蔵HDD」「3.5インチ内蔵」「内蔵ハードディスク」「3.5インチSATA」「SATA600」のいずれかを含み、「外付」を含まないHDD",
        "name_regex": r"内蔵 ?HDD|3\.5インチ ?内蔵|内蔵ハードディスク|3\.5インチ ?SATA|SATA ?600",
        "name_none": ["外付"],
        "guide": "hdd-guide", "guide_title": "外付けHDDの選び方｜テレビ録画・バックアップ、用途別に必要な容量と接続",
    },
    {
        "id": "usb-typec",
        "amazon_kw": "USBメモリ Type-C",
        "category": "usb",
        "short": "スマホにも挿せる Type-C USBメモリ",
        "title": "Type-C 端子つき USBメモリ（スマホ・タブレット用）の最安値",
        "desc": "USB Type-C 端子つき（Type-A との両端子を含む）のUSBメモリを、容量ごとに1GBあたりの価格が安い順に比較できます。",
        "lead": "スマホの写真のバックアップや、パソコンとスマホのデータの受け渡しに使える、<b>USB Type-C 端子つき</b>のUSBメモリを、容量ごとに安い順に並べました。",
        "points": [
            "Type-C 端子つきなら、Type-C 端子のスマホ・タブレット・パソコンに<b>変換アダプターなしで</b>挿せます。使う機器の端子の形を確認してください",
            "<b>Type-A と Type-C の両方</b>の端子があるタイプは、Type-A 端子しかないパソコンとスマホの両方で使えます",
            "スマホでの読み書きは、iPhone・iPad なら「ファイル」アプリ、Android なら機種のファイル管理アプリで行うのが一般的です。<b>専用アプリが必要な商品</b>もあるので、商品の説明を確認してください",
        ],
        "criteria": "商品名に「Type-C」「TypeC」「Type C」「USB-C」「USB C」「タイプC」のいずれかを含むUSBメモリ",
        "name_any": ["TYPE-C", "TYPEC", "TYPE C", "USB-C", "USB C", "タイプC"],
        "guide": "usb-guide", "guide_title": "USBメモリの選び方｜USB規格と速度の表記、Type-A・Type-C、容量と円/GBの比べ方",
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
