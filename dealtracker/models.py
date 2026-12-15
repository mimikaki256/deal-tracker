"""本体の型番から消耗品を探す機能（BACKLOG 0k）

カタログの compat（本体の型番 → 使える純正の消耗品）を全カタログ分まとめて、
  - 検索データ /taiou/models.json と、それを読む入力欄の部品（finder_html・/assets/models.js）
を作る。対応表そのもの（どの型番にどれが使えるか）は、各カタログの compat だけに書く。
"""
import hashlib
import html
import json
import re
import unicodedata

e = html.escape
GROUP = "kaden"  # 入力欄を上部に出す大分類（config の groups の id）

# 見つからない型番のときに案内する、メーカー公式の消耗品のページ（2026-12-15 にページを開いて確認したものだけ）
OFFICIAL = [
    ("パナソニック（消耗品・別売品）", "https://panasonic.jp/consumables/"),
    ("シャープ（空気清浄機の付属品・消耗品）", "https://cocorostore.jp.sharp/options/kuusei"),
    ("シャープ（掃除機の付属品・消耗品）", "https://cocorostore.jp.sharp/options/souji"),
    ("ダイキン（フィルタ・別売品）", "https://ec.daikinaircon.com/betubai2/index.html"),
    ("クリンスイ（カートリッジ交換ガイド）", "https://cleansui.com/cartridge-guide"),
    ("トレビーノ（カセッティシリーズのカートリッジ）", "https://www.torayvino.com/cartridge/cassetty/"),
    ("ブリタ（フィルターカートリッジ）", "https://www.brita.co.jp/%E8%A3%BD%E5%93%81%E4%B8%80%E8%A6%A7/%E3%83%95%E3%82%A3%E3%83%AB%E3%82%BF%E3%83%BC%E3%82%AB%E3%83%BC%E3%83%88%E3%83%AA%E3%83%83%E3%82%B8"),
]


def model_key(body: str) -> str:
    """型番の照合キー。全角・半角、大文字・小文字、ハイフン、空白の違いだけをまとめる（models.js の key と同じ規則）"""
    return re.sub(r"[\s\-\u2010-\u2015\u2212ー]", "", unicodedata.normalize("NFKC", body)).upper()


def entries(catalogs) -> list[dict]:
    """全カタログの対応表を、照合キーが同じ型番ごとに 1 つにまとめる（型番の自然な順）

    返す要素：key・body（表示する型番）・rows（capsules.compat_index の要素。カタログ・行ごと）
    """
    from . import capsules
    out: dict = {}
    for cg, summ in catalogs:
        for x in capsules.compat_index(cg, summ):
            k = model_key(x["body"])
            if k:
                out.setdefault(k, {"key": k, "body": x["body"], "rows": []})["rows"].append(x)
    return sorted(out.values(), key=lambda m: natural(m["body"]))


def natural(body: str) -> list:
    """並べ替え用（MD9 → MD10 の順にする）"""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.findall(r"\d+|\D+", body.upper())]


def buy_text(cat: dict, sm: dict, o: dict) -> str:
    """出品 1 件の「何箱・何個分でいくら」。例：1箱 2個分"""
    return f'{o["boxes"]}{sm["pk"]}・{o["cups"]}{cat["unit"]}分'


def write_data(conf, ents: list[dict], write) -> None:
    """検索データ（/taiou/models.json）と、入力欄の JS（/assets/models.js）を書く。URL はサイトのルートからの相対"""
    from .capsules import _pc, body_anchor
    from .site import yen

    def item(x, fl, sm):
        cg = x["cat"]
        d = {"t": x["kind"], "n": fl["name"]}
        if sm:
            def price(o):
                return f'{buy_text(cg, sm, o)} {yen(o["price"])}（{_pc(o["per_unit"])}円/{cg["price_unit"]}）'
            d["u"] = f'{cg["dir"]}/{fl["id"]}/'
            d["p"] = price(sm["box"])
            if sm["bulk"]:
                d["q"] = price(sm["bulk"])
        return d

    out = []
    for m in ents:
        seen, items = set(), []
        for x in m["rows"]:
            for fl, sm in x["items"]:
                if (x["cat"]["id"], fl["id"]) not in seen:
                    seen.add((x["cat"]["id"], fl["id"]))
                    items.append(item(x, fl, sm))
        x = m["rows"][0]
        out.append({"b": m["body"], "k": m["key"], "s": "、".join(dict.fromkeys(r["series"] for r in m["rows"])),
                    "a": "、".join(dict.fromkeys(r["status"] for r in m["rows"] if r["status"])),
                    "u": f'{x["cat"]["dir"]}/{x["cat"]["compat"]["dir"]}/#{body_anchor(x["body"])}', "i": items})
    write("taiou/models.json", json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    write("assets/models.js", FINDER_JS)


def finder_html(r: str, updated: str, example: str, heading: str = "", table: bool = False) -> str:
    """型番の入力欄（JS が無いときは出さず、対応表へのリンクだけ）。r はルートへの相対パス（"../" など）

    example は入力例の型番（そのページに合う本物の型番）。table=True は /taiou/ の表（#tb）も同じ語で絞り込む
    """
    ver = hashlib.sha1(FINDER_JS.encode()).hexdigest()[:8]
    stamp = re.sub(r"[^0-9]", "", updated)[:12]
    links = "".join(f'<li><a href="{e(u)}" target="_blank" rel="noopener">{e(n)}</a></li>' for n, u in OFFICIAL)
    return (f'<section class="mfind" id="mfind" data-r="{r}" data-v="{stamp}"{" data-table" if table else ""}>'
            + (f'<h2>{e(heading)}</h2>' if heading else "")
            + f'<form class="sbox" role="search" hidden><input type="search" placeholder="例：{e(example)}" aria-label="本体の型番" autocomplete="off" maxlength="60">'
            f' <button type="submit">探す</button></form>'
            f'<p class="muted small">本体の型番を入れると、使えるメーカー純正の消耗品と今日の最安を表示します。全角・半角、大文字・小文字、ハイフンの有無は区別しません。</p>'
            f'<div class="mres" aria-live="polite"></div>'
            f'<div class="mnone" hidden><p class="small">メーカー公式の消耗品のページで確かめられます（外部サイト）：</p><ul class="small">{links}</ul></div>'
            + ("" if table else f'<p class="small"><a href="{r}taiou/index.html">型番の一覧（対応表）を見る ›</a></p>')
            + f'</section><script src="{r}assets/models.js?v={ver}" defer></script>')


# 入力欄の動き。データも入力値も textContent で入れる（HTML として解釈させない）
FINDER_JS = r"""(function(){
function key(s){s=String(s||"");s=s.normalize?s.normalize("NFKC"):s;return s.replace(/[\s\-\u2010-\u2015\u2212ー]/g,"").toUpperCase()}
// 0＝同じ型番 1＝前方一致 2＝入力の方が長い（末尾に色の記号などが付いた形） 3＝途中が一致 -1＝一致しない
function rank(m,k){if(!k)return -1;if(m===k)return 0;if(m.indexOf(k)===0)return 1;if(m.length>=4&&k.indexOf(m)===0)return 2;return m.indexOf(k)>0?3:-1}
function find(list,text){var k=key(text),same=[],near=[];list.forEach(function(m){var r=rank(m.k,k);if(r===0)same.push(m);else if(r>0&&k.length>1)near.push([r,m])});
near.sort(function(a,b){return a[0]-b[0]});return{key:k,same:same,near:near.map(function(x){return x[1]})}}
if(typeof window==="undefined"||typeof document==="undefined"){return}
window.plModels={key:key,rank:rank,find:find};
function el(tag,text,cls){var n=document.createElement(tag);if(text)n.textContent=text;if(cls)n.className=cls;return n}
[].forEach.call(document.querySelectorAll(".mfind"),function(box){
var R=box.getAttribute("data-r"),form=box.querySelector("form"),q=form.querySelector("input"),res=box.querySelector(".mres"),none=box.querySelector(".mnone"),data=null,asked=false,MAX=20;
var tb=box.hasAttribute("data-table")?document.getElementById("tb"):null;
function link(text,url){var a=el("a",text);a.href=R+url;return a}
function card(m){var c=el("div","","mcard"),h=el("p"),ul=el("ul","","plain");h.appendChild(el("b",m.b));h.appendChild(el("span"," "+m.s+(m.a?"・"+m.a:""),"muted small"));c.appendChild(h);
m.i.forEach(function(i){var li=el("li");li.appendChild(el("span",i.t,"badge"));li.appendChild(document.createTextNode(" "));li.appendChild(i.u?link(i.n,i.u):el("span",i.n));
li.appendChild(el("div",i.p?"最安 "+i.p:"今日の出品なし","small"));if(i.q)li.appendChild(el("div","まとめ買いの最安 "+i.q,"small"));ul.appendChild(li)});
c.appendChild(ul);var p=el("p","","small");p.appendChild(link(m.g?m.b+" のページを見る ›":"対応表で見る ›",m.g||m.u));c.appendChild(p);return c}
function near(list,same){var d=el("div","","mnear");d.appendChild(el("p",same?"型番の一部が同じ、ほかの本体":"型番の一部が同じ本体（入力した型番とは別の型番です。使える消耗品が違うことがあります）","small"));
var ul=el("ul","","small");list.slice(0,MAX).forEach(function(m){var li=el("li");li.appendChild(link(m.b,m.g||m.u));li.appendChild(el("span"," "+m.s,"muted"));ul.appendChild(li)});d.appendChild(ul);
if(list.length>MAX)d.appendChild(el("p","ほか "+(list.length-MAX)+" 型番。型番を続けて入れると絞り込めます。","muted small"));return d}
function go(){var v=q.value.trim(),k=key(v);res.textContent="";none.hidden=true;
if(tb)[].forEach.call(tb.rows,function(r){r.hidden=!!k&&rank(r.getAttribute("data-k"),k)<0});
if(!k)return;if(!data){res.appendChild(el("p","読み込み中…","muted small"));return}
var f=find(data,v);f.same.forEach(function(m){res.appendChild(card(m))});
if(!f.same.length&&k.length>1){res.appendChild(el("p","「"+v+"」は、まだ対応表にない型番です。"));none.hidden=f.near.length>0&&k.length<4}
if(f.near.length)res.appendChild(near(f.near,f.same.length>0))}
function load(){if(asked)return;asked=true;fetch(R+"taiou/models.json?v="+box.getAttribute("data-v")).then(function(x){if(!x.ok)throw 0;return x.json()}).then(function(d){data=d;go()})
.catch(function(){asked=false;res.textContent="";res.appendChild(el("p","型番のデータを読み込めませんでした。時間をおいてお試しください。","muted small"))})}
form.hidden=false;q.addEventListener("focus",load);q.addEventListener("input",function(){load();go()});form.addEventListener("submit",function(ev){ev.preventDefault();load();go()});if(q.value){load();go()}
});
})();
"""
