#!/usr/bin/env python3
"""hkipo-video 机检脚本（只读选题包，除 audit_log.jsonl 外不改任何文件；不联网）。

用法：
  python3 hkipo_check.py screen "<线索原文>"            # G1 预筛：命中项逐条判，不命中不代表通过
  python3 hkipo_check.py screen --file <线索文件>
  python3 hkipo_check.py screen --file <线索文件> --log <目录>   # 命中的规则编号追加到 <目录>/intercept_log.jsonl，不记原文
  python3 hkipo_check.py lint <选题包目录>              # G3/G4/G6 机检
  python3 hkipo_check.py lint <选题包目录> --json       # 机器可读
  python3 hkipo_check.py scan <任意文本文件>            # 只跑词表（审已有脚本时用）
  python3 hkipo_check.py subs <脚本文件>                # 把定稿口播按 ≤14 字/行、≤2 行/屏切成字幕，逐段打印（断在词中间的手工挪一下）

退出码：0 无 ERROR；1 有 ERROR（不得交付）；2 没查成（用法或文件错误）。
"""
import argparse
import csv
import datetime
import io
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORDLIST = HERE.parent / "assets" / "wordlists.json"

# 「**口播：**」「- 口播：」「口播（15 秒）：」都认
FIELD = re.compile(r"^(?:[-*+>]\s+)*\**(口播|画面|来源|读法|要点|免责声明|字幕)\**(?:[（(][^）)]*[）)])?\**[：:]\**\s*(.*)$")
SEG = re.compile(r"^##\s+([A-Z]{1,2}-?\d+)\b(.*)$")
NET = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")
SENT_SPLIT = re.compile(r"[。！？!?；;\n]+")
FID = re.compile(r"\bF\d{2,3}\b")

PRODUCTS = {
    # product: (必备段, 事实段, {platform: (min_s, max_s)})
    "short-7": (["S1", "S3", "S7"], ["S3", "S4", "S5"], {"douyin": (60, 85), "wechat": (75, 90)}),
    "short-3min": (["T-1", "T-2", "T-3", "T-4", "T-5"], ["T-2", "T-3"], {"douyin": (150, 185), "wechat": (150, 185)}),
    "short-qa": (["Q-1", "Q-2", "Q-3", "Q-4"], ["Q-3"], {"douyin": (50, 65), "wechat": (50, 70)}),
    "long": (["L-1", "L-2", "L-3", "L-4", "L-5", "L-6"], ["L-3", "L-4"], {"bilibili": (900, 1800), "wechat": (900, 1800)}),
}
SRC_FIELDS = ["事实", "出处", "版本日期", "链接", "类型", "核验状态"]
SRC_STATUS = ["已读原文", "待主理人核验", "二手待一手"]
PLACEHOLDER = re.compile(r"^（[^）]*）$|^(官方 URL|TODO|待补)")
TITLE_TYPES = ["悬念", "数字", "对象", "对比", "反问"]
STATUS = ["READY_FOR_HUMAN_REVIEW", "NEEDS_VERIFICATION"]
META_KEYS = ["status", "episode_id", "topic", "content_line", "product", "platforms", "audience_layer",
             "scores", "total", "compliance", "gates", "keywords", "unverified_sources"]
SCORE_KEYS = ["反常度", "专业度", "可感度", "核验可行性", "合规安全度"]


def load_words(episode_dir=None):
    d = json.loads(read(WORDLIST))
    if episode_dir:
        base = Path(episode_dir).resolve()
        cands = [x / "_rules" / "wordlists.local.json" for x in [base, *list(base.parents)[:3]]]
        cands.append(Path.home() / "hkipo-episodes" / "_rules" / "wordlists.local.json")
        local = next((x for x in cands if x.exists()), None)
        if local:
            try:
                ext = json.loads(read(local))
                for k in ("terms", "patterns", "screen"):
                    for i, x in enumerate(ext.get(k, []), 1):
                        bad = _word_error(k, x)
                        if bad:
                            d.setdefault("_errors", []).append(f"本地词表 {local} 的 {k} 第 {i} 条没生效：{bad}")
                        else:
                            d[k].append(x)
            except Exception as e:  # 本地词表坏了要报出来，不能悄悄忽略
                d.setdefault("_errors", []).append(f"本地词表读取失败：{local}：{e}")
    return d


def _word_error(kind, x):
    if not isinstance(x, dict) or not x.get("id"):
        return "缺 id"
    if kind != "screen" and x.get("level") not in ("ERROR", "WARN"):
        return "level 须为 ERROR 或 WARN"
    words = x.get("words", [])
    res = x.get("regexes", []) if kind == "terms" else [x.get("regex")]
    if not isinstance(words, list) or not isinstance(res, list) or not words + res or not all(isinstance(s, str) and s for s in words + res):
        return "terms 要有 words 列表，patterns 和 screen 要有 regex"
    for s in res:
        try:
            if re.search(s, ""):
                return f"正则「{s}」能匹配空字，会每行都报"
        except re.error as e:
            return f"正则「{s}」写错了：{e}"


class Bad(Exception):
    """文件读不了、用法不对：没查成，退出码 2"""


def read(path):
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        raise Bad(f"读不了文件：{path}（{e.strerror}）")
    for enc in ("utf-8-sig", "gb18030"):
        try:
            t = data.decode(enc)
            if "\x00" not in t:
                return t.replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeDecodeError:
            pass
    raise Bad(f"不是文本文件，或编码认不出（Word 请先另存为 UTF-8 文本）：{path}")


# 只收词表会用到的繁体字，不做全文转换
TRAD = dict(zip("內買賣價漲贏穩過證認識發審綠關係門熱頂級國無問絕對風險們師務項經辦灣個這澳號碼會準時後遞單傳開縮嚴頭獨幫領資點擊預測從確應團隊創層薦營業間請歲陳黃趙劉楊吳孫馬羅彻徹東紅訊聽說讓還錢",
                "内买卖价涨赢稳过证认识发审绿关系门热顶级国无问绝对风险们师务项经办湾个这澳号码会准时后递单传开缩严头独帮领资点击预测从确应团队创层荐营业间请岁陈黄赵刘杨吴孙马罗彻彻东红讯听说让还钱"))
CJK = re.compile(r"[\u3400-\u9fff〇]")
NEG = re.compile(r"((?<!有)没有|没人敢说|(?<!是)不是|并非|不等于|不代表|不意味着|不保证|别信|别|不要|不能|不可能|不构成|谈不上|哪有)[^，。！？；｜|\n]{0,8}$")


def norm(text, join_lines=False):
    """归一化后的文本＋每个字在原文的位置：去加粗、去汉字旁的空格、全角转半角、常见繁体转简"""
    out, idx = [], []
    drop = " \t\u3000" + ("\n" if join_lines else "")
    for i, c in enumerate(text):
        if c in "*`\u200b\ufeff":
            continue
        if "\uff10" <= c <= "\uff5a" or c in "％．":
            c = chr(ord(c) - 0xFEE0)
        c = "〇" if c in "○◯" else TRAD.get(c, c)
        out.append(c)
        idx.append(i)
    keep = []
    for i, c in enumerate(out):
        if c in drop:
            a = next((x for x in reversed(out[:i]) if x not in drop), "")
            b = next((x for x in out[i + 1:] if x not in drop), "")
            if CJK.match(a) or CJK.match(b):
                continue
        keep.append(i)
    return "".join(out[i] for i in keep), [idx[i] for i in keep]


def net_len(s):
    return len(NET.findall(s))


def scan_text(text, words, where, spoken=True):
    """返回 [(level, id, rule, where, excerpt, note)]"""
    out = []
    lines, li = norm(text)
    flat, fi = norm(text, join_lines=True)  # 原字词在换行处断开也要认；正则不跨行

    def hit(t, m, s, idx, note):
        lv = t["level"]
        if lv == "ERROR" and t.get("negatable") and NEG.search(s[:m.start()]):
            lv, note = "WARN", f"{note}（前面有否定，留着要写理由）"
        a, b = idx[m.start()], idx[m.end() - 1] + 1
        out.append((lv, t["id"], t.get("rule", ""), where, text[max(0, a - 10):b + 10].replace("\n", " "), note))
    for t in words["terms"]:
        if t.get("scope") == "spoken" and not spoken:
            continue
        for w in t.get("words", []):
            for m in re.finditer(re.escape(w), flat):
                hit(t, m, flat, fi, w)
        for r in t.get("regexes", []):
            for m in re.finditer(r, lines):
                hit(t, m, lines, li, m.group(0))
    for p in words["patterns"]:
        if p.get("scope") == "spoken" and not spoken:
            continue
        for m in re.finditer(p["regex"], lines):
            hit(p, m, lines, li, p.get("note", ""))
    return out


def parse_script(path):
    """-> (front: dict, segs: [{id, title, fields{}}])"""
    lines = re.sub(r"(?s)<!--.*?-->", "", read(path)).lstrip("\n").splitlines()
    front, i = {}, 0
    if lines and lines[0].strip() == "---":
        i = 1
        while i < len(lines) and lines[i].strip() != "---":
            if ":" in lines[i]:
                k, v = lines[i].split(":", 1)
                front[k.strip()] = v.split("#")[0].strip()
            i += 1
        i += 1
    segs, cur, last = [], None, None
    for ln in lines[i:]:
        m = SEG.match(ln)
        if m:
            cur = {"id": m.group(1), "title": m.group(2).strip(), "fields": {}, "stray": []}
            segs.append(cur)
            last = None
            continue
        if cur is None:
            continue
        f = FIELD.match(ln.strip())
        if f:
            last = f.group(1)
            cur["fields"][last] = (cur["fields"].get(last, "") + "\n" + f.group(2)).strip()
        elif ln.strip() and not ln.startswith("#") and ln.strip() != "---":
            if last:
                cur["fields"][last] += "\n" + ln.strip()
            else:
                cur["stray"].append(ln.strip())
    return front, segs


def parse_sources(path):
    src, cur = {}, None
    for ln in read(path).splitlines():
        m = re.match(r"^#{2,3}\s+(F\d{2,3})\b", ln)
        if m:
            cur = m.group(1)
            src[cur] = {}
            continue
        m = re.match(r"^\s*[-*]\s*([^：:]{2,6})[：:]\s*(.*)$", ln)
        if cur and m:
            src[cur][m.group(1).strip()] = m.group(2).strip()
    return src


def md_tables(text):
    rows = []
    for ln in text.splitlines():
        if ln.strip().startswith("|") and not re.match(r"^\s*\|[\s:\-|]+\|\s*$", ln):
            rows.append([c.strip() for c in ln.strip().strip("|").split("|")])
    return rows


def lint(ep):
    ep = Path(ep)
    words = load_words(ep)
    R = []  # (level, check, file, msg)

    def add(level, check, f, msg):
        R.append((level, check, f, msg))

    for e in words.get("_errors", []):
        add("ERROR", "词表", "_rules", e)
    disclaimer = words["disclaimer"]

    scripts = sorted(ep.glob("0[12]_script_*.md"))
    if not scripts:
        add("ERROR", "文件齐全", "", "没有找到 01_script_*.md / 02_script_*.md")
    need = ["03_shots.csv", "04_titles_covers.md", "05_sources.md", "06_compliance.md",
            "07_open_questions.md", "meta.json"]
    for n in need:
        if not (ep / n).exists():
            add("ERROR", "文件齐全", n, "缺文件")

    text = {}
    for n in need[1:5]:  # 哪份读不了就报哪份，其余照查
        try:
            text[n] = read(ep / n) if (ep / n).exists() else ""
        except Bad as e:
            text[n] = ""
            add("ERROR", "文件读取", n, str(e))
    sources = parse_sources(ep / "05_sources.md") if text["05_sources.md"] else {}
    openq = text["07_open_questions.md"]
    meta = None
    if (ep / "meta.json").exists():
        try:
            meta = json.loads(read(ep / "meta.json"))
            if not isinstance(meta, dict):
                raise ValueError("最外层须是 {…}")
        except (Bad, ValueError) as e:
            meta = None
            add("ERROR", "meta.json", "meta.json", f"不是合法 JSON：{e}")

    def field(k, typ, name):
        v = (meta or {}).get(k)
        if v is None or not isinstance(v, typ):
            if meta is not None and k in meta:
                add("ERROR", "meta.json", "meta.json", f"{k} 须是{name}，现为 {json.dumps(v, ensure_ascii=False)}")
            return typ()
        return v
    # 用户点名要这个题或这个时长：分数和时长不拦，但要留下原话并进待确认清单；合规分照样拦
    override = str((meta or {}).get("user_override") or "").strip()
    if override and "用户指定" not in openq:
        add("ERROR", "用户指定", "07_open_questions.md", "meta 写了 user_override，待确认清单里要有一条「用户指定」写明他定了什么、机检为什么不放心")

    # ---- 先找逻辑
    if text["05_sources.md"]:
        head = text["05_sources.md"]
        for k in ("用户的问题", "一句话答案", "主线"):
            m = re.search(rf"{k}[：:]\s*(.+)", head)
            if not m or m.group(1).startswith("（"):
                add("ERROR", "先找逻辑", "05_sources.md", f"开头缺「{k}」")

    # ---- 来源清单 G3
    for fid, f in sources.items():
        exp = f.get("类型", "").startswith("经验观察")
        if exp and f.get("核验状态", "").startswith("已读原文"):
            add("ERROR", "来源字段", "05_sources.md", f"{fid} 是经验观察，核验状态不能写「已读原文」")
        for k in SRC_FIELDS:
            if exp and k in ("链接", "版本日期"):
                continue
            if not f.get(k) or f.get(k) in ("-", "无", "待补", "TODO"):
                add("ERROR", "来源字段", "05_sources.md", f"{fid} 缺「{k}」")
            elif PLACEHOLDER.match(f[k]) or (k in ("类型", "核验状态") and re.search(r"[｜|]", f[k])):
                add("ERROR", "来源字段", "05_sources.md", f"{fid}「{k}」还是模板原文，没有填")
        st = f.get("核验状态", "")
        if st and not any(st.startswith(s) for s in SRC_STATUS):
            add("ERROR", "来源字段", "05_sources.md", f"{fid} 核验状态须为 {'/'.join(SRC_STATUS)}，现为「{st}」")
        if st and not st.startswith("已读原文") and fid not in openq:
            add("ERROR", "未核验须进待确认", "07_open_questions.md", f"{fid} 未读原文，但待确认清单里没有它")
        if f.get("类型", "").startswith("二手"):
            add("WARN", "二手来源", "05_sources.md", f"{fid} 为二手来源，不得作唯一依据")
        if re.search(r"\d", f.get("事实", "")) and re.search(r"[%％亿万倍成家宗只]|比例|占比", f.get("事实", "")) and not f.get("口径"):
            add("ERROR", "数据口径", "05_sources.md", f"{fid} 含数字但缺「口径」（分母/样本/时点）")

    # ---- 脚本
    all_spoken = ""
    cited_by_script = []
    for sp in scripts:
        name = sp.name
        try:
            front, segs = parse_script(sp)
        except Bad as e:
            add("ERROR", "文件读取", name, str(e))
            continue
        product = front.get("product", "")
        platform = front.get("platform", "")
        mode = front.get("mode", "full")
        if product not in PRODUCTS:
            add("ERROR", "脚本头", name, f"product 须为 {list(PRODUCTS)}，现为「{product}」")
            continue
        must, fact_segs, plats = PRODUCTS[product]
        ids = [s["id"] for s in segs]
        for m in must:
            if m not in ids:
                add("ERROR", "结构", name, f"缺必备段 {m}")
        if mode not in ("full", "outline"):
            add("ERROR", "脚本头", name, f"mode 只能是 full 或 outline，现为「{mode}」")
        elif mode == "outline" and product != "long":
            add("ERROR", "脚本头", name, "outline（提纲版）只有 long 能用，短视频要写逐字稿")
        if mode != "outline" or product != "long":
            mode = "full"
        for s in segs:
            if s["stray"]:
                add("ERROR", "段落格式", name, f"{s['id']} 有没归到字段里的文字，不会被检查：「{s['stray'][0][:20]}」；口播要写成「口播：……」")
            if s["id"] in must and mode == "full" and not NET.search(s["fields"].get("口播", "")):
                add("ERROR", "段落格式", name, f"{s['id']} 没有口播")
        try:
            target = float(front.get("target_seconds", "0"))
        except ValueError:
            target = 0
        if platform in plats:
            lo, hi = plats[platform]
            if target <= 0:
                add("ERROR", "时长", name, "target_seconds 没写或不是数字")
            elif not (lo <= target <= hi):
                add("WARN" if override else "ERROR", "时长", name, f"target_seconds={target:g} 不在 {platform} 的 {lo}–{hi} 秒内" + ("（用户指定）" if override else "；用户点名要这个时长的，把他的原话写进 meta.json 的 user_override"))
            if product == "short-7" and platform == "douyin" and target > 70:
                add("WARN", "时长", name, "抖音主版建议 60–70 秒（85 为硬上限）")
        else:
            add("ERROR", "脚本头", name, f"platform「{platform}」不适用于 {product}（可选 {list(plats)}）")

        spoken_all = "\n".join(s["fields"].get("口播", "") for s in segs)
        all_spoken += "".join(NET.findall(spoken_all + disclaimer))
        cited_by_script.append((name, set(FID.findall("\n".join(s["fields"].get("来源", "") for s in segs)))))
        n = net_len(spoken_all)
        if mode == "full" and target:
            rate = n / target
            if not (4.5 <= rate <= 5.5):
                lvl = "ERROR" if (rate < 4.05 or rate > 6.05) else "WARN"
                add(lvl, "语速", name, f"净字数 {n} ÷ {target:g} 秒 = {rate:.2f} 字/秒（应 4.5–5.5）；目标净字数 {int(target*4.5)}–{int(target*5.5)}")
            else:
                add("INFO", "语速", name, f"净字数 {n} ÷ {target:g} 秒 = {rate:.2f} 字/秒")
        elif mode == "outline":
            add("INFO", "语速", name, "提纲版，不检语速")

        # 首句与单句长度
        if segs:
            first = [x for x in SENT_SPLIT.split(segs[0]["fields"].get("口播", "")) if x.strip()]
            if first and product != "long" and net_len(first[0]) > 22:
                add("ERROR", "钩子首句", name, f"首句 {net_len(first[0])} 字（应 ≤22）：{first[0][:30]}")
        long_sents = [x.strip() for x in SENT_SPLIT.split(spoken_all) if net_len(x) > 25]
        if long_sents and mode == "full":
            lvl = "WARN"
            add(lvl, "单句长度", name, f"{len(long_sents)} 句超过 25 字，如：{long_sents[0][:32]}…")

        # 电报体：连续 4 句以上每句 ≤10 字
        if mode == "full":
            run = 0
            for x in [y for y in re.split(r"[。！？!?\n]+", spoken_all) if y.strip()]:
                run = run + 1 if net_len(x) <= 10 else 0
                if run == 4:
                    add("WARN", "电报体", name, f"连续 4 句不超过 10 字，到「{x.strip()}」：并句，补上因果连接")

        # 事实段必须挂来源，且编号在白名单
        for s in segs:
            cited = FID.findall(s["fields"].get("来源", ""))
            if s["id"] in fact_segs and not cited:
                add("ERROR", "事实有源", name, f"{s['id']} 是事实/规则段，但「来源」为空")
            for c in cited:
                if c not in sources:
                    add("ERROR", "白名单", name, f"{s['id']} 引用 {c}，但 05_sources.md 里没有")
            # 口播里出现数字而本段没有来源
            if re.search(r"\d|[一二三四五六七八九十百千万亿]+(成|倍|亿|万|%)", s["fields"].get("口播", "")) and not cited \
                    and not re.match(r"^(S1|S2|S7|T-1|T-5|Q-1|Q-4|L-1|L-6)$", s["id"]):
                add("WARN", "事实有源", name, f"{s['id']} 口播含数字但未挂来源")

        # 免责声明逐字
        last = segs[-1] if segs else None
        disc = last["fields"].get("免责声明", "") if last else ""
        if disc.strip() != disclaimer:
            add("ERROR", "免责声明", name, f"收尾段「免责声明：」须逐字为：{disclaimer}｜现为：{disc.strip() or '（空）'}")

        # 互动问句
        if last and product != "short-qa" and not re.search(r"[？?]", last["fields"].get("口播", "")):
            add("WARN", "收尾互动", name, "收尾段口播里没有问句")

        # 词表
        for s in segs:
            for k in ("口播", "字幕", "免责声明"):
                if k == "免责声明":
                    continue
                for h in scan_text(s["fields"].get(k, ""), words, f"{s['id']}·{k}", spoken=True):
                    add(h[0], f"{h[1]}({h[2]})", name, f"{h[3]}：…{h[4]}…｜{h[5]}")
            for h in scan_text(s["fields"].get("画面", ""), words, f"{s['id']}·画面", spoken=False):
                add(h[0], f"{h[1]}({h[2]})", name, f"{h[3]}：…{h[4]}…｜{h[5]}")

    # 派生版本只减不增：第二个脚本引用的来源须是第一个的子集
    if len(cited_by_script) == 2 and not cited_by_script[1][1] <= cited_by_script[0][1]:
        extra = sorted(cited_by_script[1][1] - cited_by_script[0][1])
        add("WARN", "派生版本", cited_by_script[1][0], f"第二版本引用了主版本没有的来源 {extra}：派生版本只改钩子、语速、标题、结尾，不新增事实")

    # ---- 标题封面 G6
    tp = ep / "04_titles_covers.md"
    if text[tp.name]:
        txt = text[tp.name]
        rows = md_tables(txt)
        titles = [r for r in rows if len(r) >= 3 and r[0] in TITLE_TYPES]
        covers = [r for r in rows if len(r) >= 3 and re.match(r"^\d+:\d+$", r[0])]
        if len(titles) < 5:
            add("ERROR", "标题数量", tp.name, f"标题候选 {len(titles)} 个（应 ≥5，表格首列为类型）")
        for t in TITLE_TYPES:
            if not any(r[0] == t for r in titles):
                add("ERROR", "标题类型", tp.name, f"缺「{t}」式标题")
        for r in titles:
            lim = 20 if "抖音" in r[1] else 24
            L = len(re.sub(r"\s", "", r[2]))
            if L > lim:
                add("WARN", "标题字数", tp.name, f"「{r[2]}」{L} 字（{r[1]} 建议 ≤{lim}）")
        ratios = {r[0] for r in covers}
        for need_r in ("4:3", "3:4", "9:16"):
            if need_r not in ratios:
                add("ERROR", "封面比例", tp.name, f"缺 {need_r} 封面文案")
        for r in covers:
            if len(re.sub(r"\s", "", r[1])) > 10:
                add("ERROR", "封面字数", tp.name, f"{r[0]} 主标题「{r[1]}」超过 10 字")
            if len(r) > 2 and len(re.sub(r"\s", "", r[2])) > 14:
                add("ERROR", "封面字数", tp.name, f"{r[0]} 副标题「{r[2]}」超过 14 字")
        if "主推" not in txt:
            add("WARN", "主推标题", tp.name, "没有写主推标题与理由")
        # 全文扫：标题表、封面表、主推、简介；标题栏和「理由」是写给自己看的，不扫
        body = "\n".join(re.sub(r"理由[：:].*", "", ln) for ln in txt.splitlines() if not ln.startswith("#"))
        for h in scan_text(body, words, "标题/封面", spoken=True):
            add(h[0], f"{h[1]}({h[2]})", tp.name, f"…{h[4]}…｜{h[5]}")

    # ---- 分镜 G6
    cp = ep / "03_shots.csv"
    if cp.exists():
        try:
            rd = list(csv.DictReader(io.StringIO(read(cp))))
        except (Bad, csv.Error) as e:
            rd = []
            add("ERROR", "文件读取", cp.name, str(e))
        cols = rd[0].keys() if rd else []
        for c in ("镜号", "段落", "时间码", "画面", "字幕", "素材类型", "来源"):
            if c not in cols:
                add("ERROR", "分镜列", cp.name, f"缺列「{c}」")
        for row in rd:
            for screen in re.split(r"[｜|]", row.get("字幕", "") or ""):
                lines = [x for x in screen.split("/") if x.strip()]
                if len(lines) > 2:
                    add("WARN", "字幕行数", cp.name, f"镜 {row.get('镜号')}：一屏 {len(lines)} 行（应 ≤2）")
                for x in lines:
                    key = "".join(NET.findall(x))
                    if key and all_spoken and key not in all_spoken and row.get("段落", "") != "示例":
                        add("WARN", "字幕逐字", cp.name, f"镜 {row.get('镜号')}：字幕「{x.strip()}」在口播里找不到原句（字幕须照口播逐字切）")
                    if net_len(x) > 14:
                        add("WARN", "字幕行长", cp.name, f"镜 {row.get('镜号')}：「{x.strip()}」{net_len(x)} 字（应 ≤14）")
            for h in scan_text((row.get("字幕", "") or ""), words, f"镜{row.get('镜号')}·字幕", spoken=True):
                add(h[0], f"{h[1]}({h[2]})", cp.name, f"{h[3]}：…{h[4]}…｜{h[5]}")
            for h in scan_text((row.get("画面", "") or ""), words, f"镜{row.get('镜号')}·画面", spoken=False):
                add(h[0], f"{h[1]}({h[2]})", cp.name, f"{h[3]}：…{h[4]}…｜{h[5]}")
            if re.search(r"截图|文件片段|条文", row.get("画面", "") or "") and not (row.get("来源") or "").strip():
                add("ERROR", "截图标来源", cp.name, f"镜 {row.get('镜号')}：用了文件/条文画面但「来源」为空")

    # ---- meta.json
    mp = ep / "meta.json"
    if mp.exists():
        if meta is not None:
            for k in META_KEYS:
                if k not in meta:
                    add("ERROR", "meta.json", mp.name, f"缺字段 {k}")
            sc = field("scores", dict, "对象")
            for k in SCORE_KEYS:
                if not isinstance(sc.get(k), (int, float)) or not (1 <= sc.get(k, 0) <= 5):
                    add("ERROR", "评分", mp.name, f"scores.{k} 须为 1–5")
            if all(isinstance(sc.get(k), (int, float)) for k in SCORE_KEYS):
                tot = sum(sc[k] for k in SCORE_KEYS)
                if meta.get("total") != tot:
                    add("ERROR", "评分", mp.name, f"total={meta.get('total')}，五维实际合计 {tot}")
                if sc["合规安全度"] < 4:
                    add("ERROR", "选题闸", mp.name, f"合规安全度 {sc['合规安全度']}：须 ≥4 才能进脚本，用户指定也不行")
                if tot < 18:
                    add("WARN" if override else "ERROR", "选题闸", mp.name, f"五维合计 {tot}：须 ≥18 才能进脚本" + ("（用户指定）" if override else "；用户点名要做的，把他的原话写进 user_override，不要改分数"))
            cand = field("candidates", list, "列表")
            if len(cand) < 3:
                add("ERROR", "选题闸", mp.name, f"candidates {len(cand)} 个（备选选题应 ≥3）")
            if meta.get("product") == "long":
                v = sc.get("培训复用价值")
                if not isinstance(v, (int, float)) or not 1 <= v <= 5:
                    add("ERROR", "评分", mp.name, "长视频必填 scores.培训复用价值（1–5，不计入合计）")
            if meta.get("status") not in STATUS:
                add("ERROR", "终态", mp.name, f"status 须为 {STATUS}（没有「可发布」这个状态；拦截和缺输入不产生选题包）")
            gates = field("gates", dict, "对象")
            for g in ("G1", "G2", "G3", "G4", "G5", "G6"):
                if gates.get(g) not in ("PASS", "PARTIAL_BLOCK", "PASS_WITH_EDITS"):
                    add("ERROR", "闸门记录", mp.name, f"gates.{g} 须为 PASS / PARTIAL_BLOCK（拦掉了请求的一部分）/ PASS_WITH_EDITS（盲评后改过稿）")
            comp = field("compliance", dict, "对象")
            lvl = comp.get("level")
            if lvl not in ("GREEN", "YELLOW"):
                add("ERROR", "合规等级", mp.name, f"compliance.level={lvl}；RED 不出稿，交付包只能是 GREEN/YELLOW")
            if lvl == "YELLOW" and comp.get("reviewer_required") is not True:
                add("ERROR", "合规等级", mp.name, "YELLOW 必须 reviewer_required=true")
            if lvl == "YELLOW" and not comp.get("review_items"):
                add("ERROR", "合规等级", mp.name, "YELLOW 必须列出 review_items（需复核条款清单）")
            unv = sorted(f for f, v in sources.items() if not v.get("核验状态", "").startswith("已读原文"))
            if sorted(map(str, field("unverified_sources", list, "列表"))) != unv:
                add("ERROR", "meta.json", mp.name, f"unverified_sources 应为 {unv}")
            if unv and meta.get("status") == "READY_FOR_HUMAN_REVIEW":
                add("ERROR", "终态", mp.name, f"有未读原文的来源 {unv}，status 须为 NEEDS_VERIFICATION")
            if unv and lvl == "GREEN":
                add("WARN", "合规等级", mp.name, "有未读原文的来源却判 GREEN：确认这些事实不涉现行规则")
            kw = field("keywords", list, "列表")
            if not (1 <= len(kw) <= 2):
                add("WARN", "关键词", mp.name, f"keywords {len(kw)} 个（每期 1–2 个）")

    if (ep / "06_compliance.md").exists() and len(NET.findall(text["06_compliance.md"])) < 30:
        add("ERROR", "合规判定", "06_compliance.md", "几乎是空的；要有判级理由、WARN 处理和盲评")
    for n in ("06_compliance.md", "07_open_questions.md"):
        left = re.search(r"(?m)^- \[ \] ……\s*$|《……》|……，因为 ……|为什么是这一级，对应", text[n])
        if left:
            add("WARN", "模板没填", n, f"还留着模板原文「{left.group(0).strip()}」")
    if not openq.strip():
        add("ERROR", "待确认清单", "07_open_questions.md", "为空；没有待确认项也要写明「无」及理由")

    # ---- 审计日志
    try:
        with (ep / "audit_log.jsonl").open("a", encoding="utf-8") as fh:
            ts = datetime.datetime.now().isoformat(timespec="seconds")
            for lv, ck, f, msg in R:
                if lv in ("ERROR", "WARN"):
                    fh.write(json.dumps({"ts": ts, "by": "hkipo_check.lint", "level": lv, "check": ck,
                                         "file": f, "msg": msg}, ensure_ascii=False) + "\n")
            fh.write(json.dumps({"ts": ts, "by": "hkipo_check.lint", "level": "SUMMARY",
                                 "errors": sum(1 for r in R if r[0] == "ERROR"),
                                 "warns": sum(1 for r in R if r[0] == "WARN")}, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return R


def report(R, as_json=False):
    ne = sum(1 for r in R if r[0] == "ERROR")
    nw = sum(1 for r in R if r[0] == "WARN")
    if as_json:
        print(json.dumps({"errors": ne, "warns": nw,
                          "items": [dict(level=a, check=b, file=c, msg=d) for a, b, c, d in R]},
                         ensure_ascii=False, indent=1))
    else:
        for lv in ("ERROR", "WARN", "INFO"):
            for a, b, c, d in R:
                if a == lv:
                    print(f"[{a}] {b}｜{c}｜{d}")
        print(f"\n合计：ERROR {ne}，WARN {nw}。" + ("不得交付，先改 ERROR。" if ne else "ERROR 为 0；WARN 逐条在 06_compliance.md 写处理结论。"))
    return 1 if ne else 0


PAIRS = {"（": "）", "(": ")", "「": "」", "“": "”", "《": "》"}


def trim(s):
    """去掉落单在两头的引号、书名号、括号；成对的整个包住才去，「《上市规则》第18C章」不动"""
    s = s.strip()
    while s:
        inner = s[1:-1]
        if s[0] in PAIRS.values() or (s[0] in PAIRS and PAIRS[s[0]] not in s):
            s = s[1:]
        elif s[-1] in PAIRS or (s[-1] in PAIRS.values() and not any(k in s for k, v in PAIRS.items() if v == s[-1])):
            s = s[:-1]
        elif s[0] in PAIRS and s[-1] == PAIRS[s[0]] and s[-1] not in inner:
            s = inner
        else:
            break
        s = s.strip()
    return s


def split_subs(text, width=14):
    """按标点切句，再把超长的句子按长度均分；返回行列表。条号、千分位、时间（18C.03、1,000、18:30）不切开。"""
    out = []
    for clause in re.split(r"[，。！？；：、!?;\n]+|(?<![A-Za-z0-9])[.,:]|[.,:](?![A-Za-z0-9])", text):
        clause = trim(clause)
        if not clause:
            continue
        n = len(clause)
        if net_len(clause) <= width:
            out.append(clause)
            continue
        k = -(-net_len(clause) // width)
        step = -(-n // k)
        i = 0
        while i < n:
            j = min(n, i + step)
            while 0 < j < n and re.match(r"[A-Za-z0-9.,:%]", clause[j - 1]) and re.match(r"[A-Za-z0-9.,:%亿万元年月日号条章]", clause[j]):
                j += 1  # 不在数字、字母、单位中间断
            out.append(clause[i:j])
            i = j
    return out


def subs(path):
    _, segs = parse_script(Path(path))
    for s in segs:
        # 逐句分屏：一屏不跨句
        for sent in re.split(r"(?<=[。！？!?])|\n", s["fields"].get("口播", "")):
            lines = split_subs(sent or "")
            if lines:
                print(f"{s['id']}\t" + "｜".join(" / ".join(lines[i:i + 2]) for i in range(0, len(lines), 2)))
    return 0


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("screen")
    p.add_argument("text", nargs="*")
    p.add_argument("--file")
    p.add_argument("--log")
    for c in ("lint", "scan"):
        p = sub.add_parser(c)
        p.add_argument("path")
        p.add_argument("--json", action="store_true")
    sub.add_parser("subs").add_argument("path")
    a = ap.parse_args(argv[1:])
    if a.cmd == "subs":
        return subs(a.path)
    if a.cmd == "lint":
        if not Path(a.path).is_dir():
            raise Bad(f"没有这个选题包目录：{a.path}")
        return report(lint(a.path), a.json)
    if a.cmd == "scan":
        text, name = read(a.path), Path(a.path).name
        if not text.strip():
            raise Bad(f"文件是空的：{a.path}")
        words = load_words(Path(a.path).resolve().parent)
        R = [("ERROR", "词表", "_rules", e) for e in words.get("_errors", [])]
        R += [(h[0], f"{h[1]}({h[2]})", name, f"…{h[4]}…｜{h[5]}") for h in scan_text(text, words, "", True)]
        if words["disclaimer"] not in text:
            R.append(("ERROR", "免责声明", name, f"未找到逐字一致的免责声明：{words['disclaimer']}"))
        return report(R, a.json)
    text = read(a.file) if a.file else " ".join(a.text)
    if not text.strip():
        raise Bad("线索是空的")
    words = load_words(".")
    for e in words.get("_errors", []):
        print(f"[ERROR] {e}", file=sys.stderr)
    s, _ = norm(text, join_lines=True)
    hits = [{"id": x["id"], "hit": m.group(0), "ctx": s[max(0, m.start() - 10):m.end() + 10]} for x in words["screen"] for m in re.finditer(x["regex"], s)]
    if a.log:  # 只记规则编号，不留线索原文：里面可能就有客户信息
        logdir = Path(a.log).expanduser()
        logdir.mkdir(parents=True, exist_ok=True)
        with (logdir / "intercept_log.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": datetime.datetime.now().isoformat(timespec="seconds"), "by": "hkipo_check.screen",
                                 "hits": sorted({h["id"] for h in hits})}, ensure_ascii=False) + "\n")
    print(json.dumps({"hits": hits, "note": "命中项须逐条按 G1 判定；0 命中不代表通过，仍要人脑过一遍「能否被反推回客户或项目」。"},
                     ensure_ascii=False, indent=1))
    return 1 if hits else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Bad as e:
        print(f"没查成：{e}", file=sys.stderr)
        sys.exit(2)
