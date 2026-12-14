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
        # Transcend ESD410C（公式：「最大20Gbpsの伝送速度」・USB 3.2 Gen 2x2 (USB 20Gbps)。型番表に 1TB TS1TESD410C・2TB TS2TESD410C）
        "TS1TESD410C": {"cap": 1000, "usb_gbps": 20, "src": "https://jp.transcend-info.com/product/portable-ssd/esd410c"},
        "TS2TESD410C": {"cap": 2000, "usb_gbps": 20, "src": "https://jp.transcend-info.com/product/portable-ssd/esd410c"},
        # BUFFALO SSD-PHP（公式の仕様表：USB 3.2(Gen 2)・Type-C。型番表に 500GB/1TB/2TB/4TB）。末尾 -BA の店ごとの表記揺れ（/D 等）は除いて判定する
        "SSDPHP500U3BA": {"cap": 500, "usb_gbps": 10, "src": "https://www.buffalo.jp/product/detail/ssd-php2.0u3-ba.html"},
        "SSDPHP10U3BA": {"cap": 1000, "usb_gbps": 10, "src": "https://www.buffalo.jp/product/detail/ssd-php2.0u3-ba.html"},
        "SSDPHP20U3BA": {"cap": 2000, "usb_gbps": 10, "src": "https://www.buffalo.jp/product/detail/ssd-php2.0u3-ba.html"},
        "SSDPHP40U3BA": {"cap": 4000, "usb_gbps": 10, "src": "https://www.buffalo.jp/product/detail/ssd-php2.0u3-ba.html"},
        # BUFFALO SSD-PST（公式の仕様表：USB 3.2(Gen 2)。型番表に 250GB/500GB/1TB）
        "SSDPST250U3BA": {"cap": 250, "usb_gbps": 10, "src": "https://www.buffalo.jp/product/detail/ssd-pst1.0u3-ba.html"},
        "SSDPST500U3BA": {"cap": 500, "usb_gbps": 10, "src": "https://www.buffalo.jp/product/detail/ssd-pst1.0u3-ba.html"},
        "SSDPST10U3BA": {"cap": 1000, "usb_gbps": 10, "src": "https://www.buffalo.jp/product/detail/ssd-pst1.0u3-ba.html"},
        # ロジテック LMD-PBV（公式の仕様表：USB 20Gbps(USB3.2(Gen2x2))・Type-C。型番表に 500GB/1TB/2TB）
        "LMDPBV050UC": {"cap": 500, "usb_gbps": 20, "src": "https://www.logitec.co.jp/products/ssd/lmdpbv/"},
        "LMDPBV100UC": {"cap": 1000, "usb_gbps": 20, "src": "https://www.logitec.co.jp/products/ssd/lmdpbv/"},
        "LMDPBV200UC": {"cap": 2000, "usb_gbps": 20, "src": "https://www.logitec.co.jp/products/ssd/lmdpbv/"},
        # サンワサプライ 600-USSD（サンワダイレクト公式の仕様表：USB3.2 Gen2(USB3.1 Gen2)準拠。ラインナップに 256GS/512GS/1TBS/1TBBK/2TBS/2TBBK）
        "600USSD256GS": {"cap": 256, "usb_gbps": 10, "src": "https://direct.sanwa.co.jp/ItemPage/600-USSD1TBS"},
        "600USSD512GS": {"cap": 512, "usb_gbps": 10, "src": "https://direct.sanwa.co.jp/ItemPage/600-USSD1TBS"},
        "600USSD1TBS": {"cap": 1000, "usb_gbps": 10, "src": "https://direct.sanwa.co.jp/ItemPage/600-USSD1TBS"},
        "600USSD1TBBK": {"cap": 1000, "usb_gbps": 10, "src": "https://direct.sanwa.co.jp/ItemPage/600-USSD1TBS"},
        "600USSD2TBS": {"cap": 2000, "usb_gbps": 10, "src": "https://direct.sanwa.co.jp/ItemPage/600-USSD1TBS"},
        "600USSD2TBBK": {"cap": 2000, "usb_gbps": 10, "src": "https://direct.sanwa.co.jp/ItemPage/600-USSD1TBS"},
        # サンワサプライ 600-USSH2TB（公式の仕様表：USB 20Gbps（USB3.2 Gen2×2）準拠。旧版の取扱説明書が USB10Gbps のため、控えめに 10 とする）
        "600USSH2TB": {"cap": 2000, "usb_gbps": 10, "src": "https://direct.sanwa.co.jp/ItemPage/600-USSH2TB"},
        # 内蔵 M.2（pcie は PCIe の世代、nand はメモリの種類）。公式の型番表は末尾 N/R（色・流通の違い）。
        # 店によって末尾 J の表記があるが、公式で同じ商品と確かめられるまで候補から外す（2026-12-14 のユーザーの決定。
        # 容量ごとの表には残る）。型番の直後が J の出品は _BAD_SUFFIX で外す
        # KIOXIA EXCERIA PLUS G3（PCIe Gen4 x4・M.2 2280・BiCS FLASH TLC。1TB/2TB）
        "SSDCK10N4PLG3": {"kind": "m2", "cap": 1000, "pcie": 4, "nand": "TLC", "src": "https://www.kioxia.com/ja-jp/personal/ssd/exceria-plus-g3-nvme-ssd.html"},
        "SSDCK20N4PLG3": {"kind": "m2", "cap": 2000, "pcie": 4, "nand": "TLC", "src": "https://www.kioxia.com/ja-jp/personal/ssd/exceria-plus-g3-nvme-ssd.html"},
        # KIOXIA EXCERIA BASIC（PCIe Gen4 x4・M.2 2280・BiCS FLASH QLC。1TB/2TB）
        "SSDCK10N4B": {"kind": "m2", "cap": 1000, "pcie": 4, "nand": "QLC", "src": "https://www.kioxia.com/ja-jp/personal/ssd/exceria-basic.html"},
        "SSDCK20N4B": {"kind": "m2", "cap": 2000, "pcie": 4, "nand": "QLC", "src": "https://www.kioxia.com/ja-jp/personal/ssd/exceria-basic.html"},
        # プリンストン PHD-ISM2G5DL（公式の仕様表：PCIe 5.0 x4 NVMe・M.2 2280・TLC NAND。1TB は -1T、2TB は -2T）
        "PHDISM2G5DL1T": {"kind": "m2", "cap": 1000, "pcie": 5, "nand": "TLC", "src": "https://www.princeton.co.jp/product/storage/phdism2g5dl.html"},
        "PHDISM2G5DL2T": {"kind": "m2", "cap": 2000, "pcie": 5, "nand": "TLC", "src": "https://www.princeton.co.jp/product/storage/phdism2g5dl.html"},
        # 内蔵 2.5インチ SATA。Transcend SSD220Q（公式：2.5" SSD・SATA-III 6Gb/s・QLC。500GB/1TB/2TB の型番表あり）
        "TS500GSSD220Q": {"kind": "sata", "cap": 500, "nand": "QLC", "src": "https://jp.transcend-info.com/product/internal-ssd/ssd220q"},
        "TS1TSSD220Q": {"kind": "sata", "cap": 1000, "nand": "QLC", "src": "https://jp.transcend-info.com/product/internal-ssd/ssd220q"},
        "TS2TSSD220Q": {"kind": "sata", "cap": 2000, "nand": "QLC", "src": "https://jp.transcend-info.com/product/internal-ssd/ssd220q"},
    },
    "microsd": {
        # microSD は種類が無いので kind は "all"。v はビデオスピードクラス、a はアプリケーションパフォーマンスクラス、
        # endurance は公式の製品名・説明が高耐久（ドライブレコーダー向け）であること。型番の末尾（流通の違い：JN3MD/GN6MN など）は除いて判定する
        # SanDisk Extreme microSD UHS-I（公式：UHSスピードクラス3（U3）・ビデオスピードクラス30（V30）・A2。64GB は SDSQXAH、128GB は SDSQXAA、256GB 以上は SDSQXAV）
        "SDSQXAH064G": {"kind": "all", "cap": 64, "u": 3, "v": 30, "a": 2, "src": "https://www.sandisk.com/ja-jp/products/memory-cards/microsd-cards/sandisk-extreme-uhs-i-microsd"},
        "SDSQXAA128G": {"kind": "all", "cap": 128, "u": 3, "v": 30, "a": 2, "src": "https://www.sandisk.com/ja-jp/products/memory-cards/microsd-cards/sandisk-extreme-uhs-i-microsd"},
        "SDSQXAV256G": {"kind": "all", "cap": 256, "u": 3, "v": 30, "a": 2, "src": "https://www.sandisk.com/ja-jp/products/memory-cards/microsd-cards/sandisk-extreme-uhs-i-microsd"},
        "SDSQXAV512G": {"kind": "all", "cap": 512, "u": 3, "v": 30, "a": 2, "src": "https://www.sandisk.com/ja-jp/products/memory-cards/microsd-cards/sandisk-extreme-uhs-i-microsd"},
        "SDSQXAV1T00": {"kind": "all", "cap": 1000, "u": 3, "v": 30, "a": 2, "src": "https://www.sandisk.com/ja-jp/products/memory-cards/microsd-cards/sandisk-extreme-uhs-i-microsd"},
        # SanDisk High Endurance microSD（公式：ドライブレコーダー・ホームモニタリング向けの高耐久・クラス10・U3・V30。32GB〜512GB は SDSQQNR）
        "SDSQQNR032G": {"kind": "all", "cap": 32, "u": 3, "v": 30, "endurance": True, "src": "https://www.sandisk.com/ja-jp/products/memory-cards/microsd-cards/sandisk-high-endurance-uhs-i-microsd"},
        "SDSQQNR064G": {"kind": "all", "cap": 64, "u": 3, "v": 30, "endurance": True, "src": "https://www.sandisk.com/ja-jp/products/memory-cards/microsd-cards/sandisk-high-endurance-uhs-i-microsd"},
        "SDSQQNR128G": {"kind": "all", "cap": 128, "u": 3, "v": 30, "endurance": True, "src": "https://www.sandisk.com/ja-jp/products/memory-cards/microsd-cards/sandisk-high-endurance-uhs-i-microsd"},
        "SDSQQNR256G": {"kind": "all", "cap": 256, "u": 3, "v": 30, "endurance": True, "src": "https://www.sandisk.com/ja-jp/products/memory-cards/microsd-cards/sandisk-high-endurance-uhs-i-microsd"},
        "SDSQQNR512G": {"kind": "all", "cap": 512, "u": 3, "v": 30, "endurance": True, "src": "https://www.sandisk.com/ja-jp/products/memory-cards/microsd-cards/sandisk-high-endurance-uhs-i-microsd"},
        # Transcend microSDXC 300S（公式の型番表：128GB〜512GB は U3・V30・A1。256GB 以上は変換アダプタ付きの -A のみ）
        "TS128GUSD300S": {"kind": "all", "cap": 128, "u": 3, "v": 30, "a": 1, "src": "https://jp.transcend-info.com/product/memory-card/usd300s"},
        "TS256GUSD300S": {"kind": "all", "cap": 256, "u": 3, "v": 30, "a": 1, "src": "https://jp.transcend-info.com/product/memory-card/usd300s"},
        "TS512GUSD300S": {"kind": "all", "cap": 512, "u": 3, "v": 30, "a": 1, "src": "https://jp.transcend-info.com/product/memory-card/usd300s"},
        # Transcend microSDXC 350V（公式：「高耐久」の見出しでドライブレコーダー・監視カメラ向け。型番表で 64GB は C10・U1、128GB 以上は U3・V30。A の表記なし）
        "TS64GUSD350V": {"kind": "all", "cap": 64, "u": 1, "endurance": True, "src": "https://jp.transcend-info.com/product/memory-card/usd350v"},
        "TS128GUSD350V": {"kind": "all", "cap": 128, "u": 3, "v": 30, "endurance": True, "src": "https://jp.transcend-info.com/product/memory-card/usd350v"},
        "TS256GUSD350V": {"kind": "all", "cap": 256, "u": 3, "v": 30, "endurance": True, "src": "https://jp.transcend-info.com/product/memory-card/usd350v"},
        # Transcend microSDHC USDC10V（公式：ドライブレコーダー・監視カメラなど書き込み頻度の高い用途向けの高耐久。型番表で 16GB/32GB とも C10・U1。V・A の表記なし）
        "TS16GUSDHC10V": {"kind": "all", "cap": 16, "u": 1, "endurance": True, "src": "https://jp.transcend-info.com/product/memory-card/usdc10v"},
        "TS32GUSDHC10V": {"kind": "all", "cap": 32, "u": 1, "endurance": True, "src": "https://jp.transcend-info.com/product/memory-card/usdc10v"},
    },
    "battery": {
        # モバイルバッテリーは種類が無いので kind は "all"。cap は容量（mAh）、w は USB PD の1ポートの最大出力（W）。
        # エレコム（DE-C55L・EC-C74L 等）は公式が自動取得を拒み（403）、Anker（A1383 等）は 429 で確かめられず見送り。
        # MOTTERU MOT-MB10001 は公式に同型番の仕様が無く（MOT-MB10001Z は PD20W で別型番）見送り
        # MOTTERU MOT-MBSS20001（公式の仕様表：20,000mAh・Type-C1/C2 とも単独使用時 PD65W）
        "MOTMBSS20001": {"kind": "all", "cap": 20000, "w": 65, "src": "https://motteru.co.jp/product/mobile_battery/20000mah/mot-mbss20001/"},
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
    ("ssd", "sata"): [
        {"id": "sata-500gb", "title": "500GB の条件に合う最安", "cap": 500,
         "why": "選び方ガイドの「容量は少し余裕を持つ」「円/GBで比べる」に沿って、容量を500GBに決めて1GBあたりの安さで並べます（2.5インチ SATA の型番だけ）。",
         "guide": GUIDE, "sec": "3. 容量は「少し余裕」を持つ"},
        {"id": "sata-1tb", "title": "1TB の条件に合う最安", "cap": 1000,
         "why": "同じく容量を1TBに決めて、1GBあたりの安さで並べます（2.5インチ SATA の型番だけ）。",
         "guide": GUIDE, "sec": "3. 容量は「少し余裕」を持つ"},
        {"id": "sata-tlc", "title": "メモリが TLC の条件に合う最安", "nand": "TLC",
         "why": "選び方ガイドの「頻繁に大量の書き込みをするなら TLC を選ぶと安心」に沿って、メモリの種類が TLC と公式に書かれた 2.5インチ SATA の型番だけから1GBあたりの安さで並べます。",
         "guide": GUIDE, "sec": "4. 耐久性の目安：TBW とメモリの種類"},
    ],
    ("microsd", "all"): [
        {"id": "sd-128gb", "title": "128GB の条件に合う最安", "cap": 128,
         "why": "選び方ガイドの「本当に安いかは円/GBで比べる」に沿って、容量を128GBに決めて1GBあたりの安さで並べます。",
         "guide": "microsd-guide", "sec": "7. 本当に安いかは「円/GB」で比べる"},
        {"id": "sd-256gb", "title": "256GB の条件に合う最安", "cap": 256,
         "why": "同じく容量を256GBに決めて、1GBあたりの安さで並べます。",
         "guide": "microsd-guide", "sec": "7. 本当に安いかは「円/GB」で比べる"},
        {"id": "sd-v30", "title": "U3／V30 以上（4K動画向け）の条件に合う最安", "min_v": 30,
         "why": "選び方ガイドの用途別の目安「アクションカメラ・ドローン（4K動画）は U3／V30 以上」に沿って、V30 以上と公式に書かれた型番だけから1GBあたりの安さで並べます（容量は問いません）。",
         "guide": "microsd-guide", "sec": "5. 用途別の目安"},
        {"id": "sd-a1", "title": "A1 以上（アプリやゲーム向け）の条件に合う最安", "min_a": 1,
         "why": "選び方ガイドの「スマホやゲーム機にアプリやゲームを入れて使うなら A1 以上」に沿って、A1／A2 と公式に書かれた型番だけから1GBあたりの安さで並べます（A2 の性能を生かすには機器側の対応が必要な場合があります）。",
         "guide": "microsd-guide", "sec": "3. A1／A2：アプリや小さなデータの速さ"},
        {"id": "sd-endurance", "title": "高耐久（ドライブレコーダー向け）の条件に合う最安", "endurance": True,
         "why": "選び方ガイドの用途別の目安「ドライブレコーダーは書き換えに強い高耐久の表記があるもの」に沿って、メーカー公式で高耐久の製品とされている型番だけから1GBあたりの安さで並べます。",
         "guide": "microsd-guide", "sec": "5. 用途別の目安"},
    ],
    ("battery", "all"): [
        {"id": "bt-45w", "title": "PD 45W 以上（ノートPC も充電）の条件に合う最安", "min_w": 45,
         "why": "選び方ガイドの出力の目安「ノートPCは45〜65W以上」に沿って、USB PD で1ポート45W以上と公式に書かれた型番だけから1000mAhあたりの安さで並べます（容量は問いません。ノートPC側の必要な出力はメーカーの仕様で確認してください）。",
         "guide": "battery-guide", "sec": "2. 出力（W）と PD 対応"},
        {"id": "bt-daily", "title": "5,000〜10,000mAh（毎日持ち歩く）の条件に合う最安", "cap_min": 5000, "cap_max": 10000,
         "why": "選び方ガイドの「毎日持ち歩くなら、5,000〜10,000mAhが、軽く、扱いやすい」に沿って、容量がこの範囲と公式に書かれた型番だけから1000mAhあたりの安さで並べます。",
         "guide": "battery-guide", "sec": "3. 大きさ・重さとのバランス"},
        {"id": "bt-20000", "title": "20,000mAh 前後（旅行・災害への備え）の条件に合う最安", "cap_min": 18000, "cap_max": 22000,
         "why": "選び方ガイドの「旅行や災害への備えには、20,000mAh 前後が安心だが、重くなる」に沿って、容量が20,000mAh前後（18,000〜22,000mAh）と公式に書かれた型番だけから1000mAhあたりの安さで並べます。",
         "guide": "battery-guide", "sec": "3. 大きさ・重さとのバランス"},
    ],
}

# 候補の前に出す「基準の種類」（カテゴリごと）
BASIS = {"ssd": "容量・接続の規格・メモリの種類", "microsd": "容量・速度クラス（V30）・アプリの性能（A1/A2）・高耐久",
         "battery": "容量（mAh）・USB PD の出力（W）"}

# 商品名に書かれた出力（W）。条件の出力より大きい記載が1つも無ければ食い違いとして外す
_WATTS = re.compile(r"(\d+(?:\.\d+)?)\s*W(?![A-Z])")

# 商品名に書かれていれば microSD の条件と食い違う記載
_SD_SLOW = re.compile(r"(?<![A-Z0-9])(?:V(?:6|10|20)|U1)(?![0-9])")

for (_c, _k), _sets in SETS.items():  # セットに種類を持たせ、別の種類の型番（内蔵を外付けの容量の条件など）に当てないようにする
    for _st in _sets:
        _st["kind"] = _k


def _norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", unicodedata.normalize("NFKC", s).upper())


# 型番の頭 → 型番の直後に続くと候補から外す文字（公式の型番表に無い末尾）。KIOXIA の内蔵 M.2 は公式が末尾 N/R だけで、
# 末尾 J は公式で同じ商品と確かめられていない（2026-12-14 のユーザーの決定）
_BAD_SUFFIX = {"SSDCK": "J"}


def model_of(cat_id: str, name: str):
    """商品名に許可リストの型番があれば (型番, 仕様) を返す。公式の型番表に無い末尾が続くものは当てない"""
    n = _norm(name)
    for m, spec in MODELS.get(cat_id, {}).items():
        i = n.find(m)
        if i < 0:
            continue
        bad = next((s for h, s in _BAD_SUFFIX.items() if m.startswith(h)), "")
        nxt = n[i + len(m):i + len(m) + 1]
        if bad and nxt and nxt in bad:
            return None, None
        return m, spec
    return None, None


def match(cat_id: str, st: dict, x: dict):
    """出品 x が条件のセット st を満たせば (型番, 仕様) を返す。満たさなければ None"""
    it = x["it"]
    m, spec = model_of(cat_id, it["name"])
    cap = it["mah"] if cat_id == "battery" else it["capacity_gb"]  # モバイルバッテリーの容量は mAh の列
    if not m or not x.get("up") or cap != spec["cap"]:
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
    if st.get("min_v") and (spec.get("v", 0) < st["min_v"] or _SD_SLOW.search(name_u)):
        return None
    if st.get("min_a") and spec.get("a", 0) < st["min_a"]:
        return None
    if st.get("endurance") and not spec.get("endurance"):
        return None
    if st.get("cap_min") and not st["cap_min"] <= spec["cap"] <= st["cap_max"]:
        return None
    if st.get("min_w"):
        if spec.get("w", 0) < st["min_w"]:
            return None
        ws = [float(w) for w in _WATTS.findall(name_u)]
        if ws and max(ws) < st["min_w"]:  # 商品名の出力の記載と食い違うものは外す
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
