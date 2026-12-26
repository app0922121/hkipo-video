#!/usr/bin/env python3
"""hkipo_check.py 的金标测试：python3 tests/test_check.py（无依赖）。
覆盖：红线词召回、别误杀、免责声明逐字、G1 预筛、词表文件完整性。"""
import importlib.util, json, re, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("chk", ROOT / "scripts" / "hkipo_check.py")
chk = importlib.util.module_from_spec(spec); spec.loader.exec_module(chk)
W = chk.load_words()
fails = []

def ids(text, spoken=True):
    return {h[1] for h in chk.scan_text(text, W, "", spoken) if h[0] == "ERROR"}

MUST_HIT = {
    "据内部消息，今年会放开": "W-内幕",
    "这家公司聆讯肯定能过": "W-政策预测",
    "我是某某律所的合伙人": "R-身份自述",
    "我们所去年做了三单": "W-身份",
    "美国、英国、香港这些国家": "R-涉港称国",
    "新加坡和香港都有类似制度": "R-涉港并列",
    "红筹彻底放开了": "W-定调",
    "评论区扣 1 领清单": "W-导流",
    "二〇二三年发布": "R-汉字纪年",
    "这只票值得买": "W-荐股",
    "股份代号：1234": "R-股票代码",
    "创始人内斗的八卦": "W-八卦",
    "这次算是彻底讲明白了": "W-绝对化",
    "我所在的团队做过": "W-身份",
    "请到一位资深律师": "R-职务头衔",
    "他是创始合伙人": "R-职务头衔",
}
MUST_NOT_HIT = [
    "这跟我有什么关系",
    "内幕交易的边界到底在哪",
    "美国、英国和中国香港的做法不同",
    "有限合伙人不参与管理",
    "最后说一个细节，最近三年的数据",
    "第一步先看风险因素这一章",
    "保荐人、律师、会计师各管一段",
    "两边律师坐下来谈，跟你有关系吗",
    "具体以官方发布及执业律师意见为准",
    "港交所《上市规则》第 18C 章",
]
for text, rid in MUST_HIT.items():
    if rid not in ids(text):
        fails.append(f"漏报：「{text}」应命中 {rid}，实得 {ids(text)}")
for text in MUST_NOT_HIT:
    if ids(text):
        fails.append(f"误杀：「{text}」命中 {ids(text)}")

# G1 预筛
WARN_HIT = {"公开的公示我翻了十八期": "R-代称亲历", "今年6月底到9月": "R-今年"}
WARN_CLEAN = ["公开的十八期公示里写着", "2026年6月底到9月"]
for t, rid in WARN_HIT.items():
    if rid not in {h[1] for h in chk.scan_text(t, W, "", True)}:
        fails.append(f"漏报：「{t}」应命中 {rid}")
for t in WARN_CLEAN:
    if {"R-代称亲历", "R-今年"} & {h[1] for h in chk.scan_text(t, W, "", True)}:
        fails.append(f"误报：「{t}」")

SCREEN_HIT = ["我们刚接了一家准备明年递表的公司，名字隐掉就行", "帮我分析它能不能过、值不值得打新", "片尾加一句我是XX律所合伙人，私信我"]
SCREEN_CLEAN = ["同股不同权为什么美国随便用、香港要走特殊通道", "做一期一口气看懂红筹上市全流程"]
def screen(t):
    return [s["id"] for s in W["screen"] if re.search(s["regex"], t)]
for t in SCREEN_HIT:
    if not screen(t): fails.append(f"G1 漏报：{t}")
for t in SCREEN_CLEAN:
    if screen(t): fails.append(f"G1 误报：{t} → {screen(t)}")

# 词表完整性
seen = set()
for x in W["terms"] + W["patterns"]:
    if x["id"] in seen: fails.append(f"词表编号重复：{x['id']}")
    seen.add(x["id"])
    if x["level"] not in ("ERROR", "WARN"): fails.append(f"{x['id']} level 非法")
    if not x.get("rule"): fails.append(f"{x['id']} 缺 rule")
    if "regex" in x:
        try: re.compile(x["regex"])
        except re.error as e: fails.append(f"{x['id']} 正则坏了：{e}")
if W["disclaimer"] != "本文基于公开信息整理，仅供交流参考，不构成法律意见或投资建议。":
    fails.append("免责声明固定文本被改动")
# 模板里的免责声明与词表一致
if W["disclaimer"] not in (ROOT / "assets" / "templates" / "script.md").read_text(encoding="utf-8"):
    fails.append("脚本模板里的免责声明与固定文本不一致")
# SKILL.md 提到的 references 文件都存在
skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
for ref in set(re.findall(r"`((?:references|assets|scripts)/[\w./-]+)`", skill)):
    if not (ROOT / ref).exists(): fails.append(f"SKILL.md 引用了不存在的文件：{ref}")



class Gold(unittest.TestCase):
    def test_gold(self):
        self.assertEqual(fails, [])


if __name__ == "__main__":
    print("\n".join(fails) if fails else f"全部通过：{len(MUST_HIT)} 条应命中、{len(MUST_NOT_HIT)} 条不应命中、{len(SCREEN_HIT)+len(SCREEN_CLEAN)} 条预筛、词表与引用完整性")
    sys.exit(1 if fails else 0)
