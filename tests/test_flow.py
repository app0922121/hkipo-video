"""整条流程的回归：先造一份合格选题包，再改坏一处，看机检报不报。不联网。
用法: python3 -m unittest discover tests
"""
import datetime as dt, importlib.util, json, os, re, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = Path(os.environ.get("HKIPO_ROOT") or ROOT) / "scripts"
D = "本文基于公开信息整理，仅供交流参考，不构成法律意见或投资建议。"


def load(name):
    spec = importlib.util.spec_from_file_location(name, S / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    old, sys.argv = sys.argv, [name]
    try:
        spec.loader.exec_module(m)
    finally:
        sys.argv = old
    return m


class Pack(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.d = self.tmp / "ep"
        self.d.mkdir()
        body = "这笔钱分成几块，因为每家公司请的机构不一样，所以数字差得很远。"
        self.put("01_script_douyin.md", f"""---
episode_id: 20261227-t
product: short-qa
platform: douyin
target_seconds: 60
mode: full
---
## Q-1 问题｜0–5s
口播：老板常问，去香港上市到底要花多少钱？
画面：大字报
来源：-

## Q-2 结论｜5–20s
口播：先说答案，大头是承销的佣金，它跟着募资的规模走，所以募得越多付得越多。
画面：要点卡
来源：-

## Q-3 变量｜20–48s
口播：{body * 8}
画面：图表
来源：F01

## Q-4 收尾｜48–60s
口播：回去先列一张表，把要请的机构写上去，再去问每一家怎么收费，比来比去心里就有数了。
画面：尾屏
来源：-
免责声明：{D}
""")
        self.put("03_shots.csv", "镜号,段落,时间码,画面,字幕,素材类型,来源\n1,Q-1,0-3s,大字报,老板常问,自制动画,-\n")
        titles = "".join(f"|{t}|抖音|上市要花多少钱{i}|\n" for i, t in enumerate(["悬念", "数字", "对象", "对比", "反问"]))
        covers = "".join(f"|{r}|上市花多少|一张表|\n" for r in ("4:3", "3:4", "9:16"))
        self.put("04_titles_covers.md", f"|类型|平台|标题|\n|---|---|---|\n{titles}\n主推（抖音）：上市要花多少钱1 理由：直接问\n\n|比例|主标题|副标题|\n|---|---|---|\n{covers}")
        self.put("05_sources.md", "- 用户的问题：要花多少钱\n- 一句话答案：佣金是大头\n- 主线：因为所以\n\n## F01\n- 事实：佣金跟募资额挂钩\n- 出处：招股章程\n- 版本日期：2026年12月1日\n- 链接：https://x\n- 类型：公开披露文件\n- 核验状态：已读原文\n- 口径：不适用\n")
        self.put("06_compliance.md", "等级：GREEN。判定理由：只讲公开文件里的费用构成，不涉及具体公司评价和现行规则解读。WARN 已逐条处理，盲评五张画像都过。")
        self.put("07_open_questions.md", "无，来源都读过原文。")
        self.meta = {"status": "READY_FOR_HUMAN_REVIEW", "episode_id": "t", "topic": "t", "content_line": "L3", "product": "short-qa", "platforms": ["douyin"], "audience_layer": "C",
                     "keywords": ["费用"], "scores": {"反常度": 4, "专业度": 4, "可感度": 4, "核验可行性": 4, "合规安全度": 5}, "total": 21, "candidates": [1, 2, 3],
                     "compliance": {"level": "GREEN"}, "gates": {f"G{i}": "PASS" for i in range(1, 7)}, "unverified_sources": []}
        self.m()

    def m(self, **kw):
        self.put("meta.json", json.dumps({**self.meta, **kw}, ensure_ascii=False))

    def put(self, n, t, enc="utf-8"):
        (self.d / n).write_bytes(t.encode(enc))

    def sub(self, n, a, b):
        t = (self.d / n).read_text(encoding="utf-8")
        self.assertIn(a, t)
        self.put(n, t.replace(a, b, 1))

    def cli(self, *a, script="hkipo_check.py", stdin=None):
        r = subprocess.run([sys.executable, "-B", str(S / script), *map(str, a)], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def lint(self):
        return self.cli("lint", self.d)

    def bad(self, word):
        c, o = self.lint()
        self.assertEqual(c, 1, o); self.assertRegex(o, r"\[ERROR\][^\n]*" + word)


class Lint(Pack):
    def test_good(self):
        c, o = self.lint(); self.assertEqual(c, 0, o)

    def test_field_formats(self):
        for f in ("**口播：**", "- 口播：", "**口播**：", "口播（15 秒）："):
            self.setUp(); self.sub("01_script_douyin.md", "口播：先说答案", f + "加微信领资料，先说答案"); self.bad("W-导流")

    def test_stray_and_empty(self):
        self.sub("01_script_douyin.md", "口播：先说答案", "旁白：先说答案"); self.bad("Q-2")

    def test_mode(self):
        for x in ("FULL", "outline"):
            self.setUp(); self.sub("01_script_douyin.md", "mode: full", "mode: " + x); self.bad("脚本头")

    def test_titles_file_scanned(self):
        for x in ("主推（视频号）：内部消息，稳赚", "## 简介\n加微信领资料"):
            self.setUp(); self.put("04_titles_covers.md", (self.d / "04_titles_covers.md").read_text(encoding="utf-8") + "\n" + x + "\n"); self.bad("W-")

    def test_encodings(self):
        self.put("03_shots.csv", (self.d / "03_shots.csv").read_text(encoding="utf-8"), "gb18030")
        t = (self.d / "01_script_douyin.md").read_text(encoding="utf-8")
        self.put("01_script_douyin.md", "\ufeff" + t.replace("\n", "\r\n"))
        self.assertEqual(self.lint()[0], 0, self.lint()[1])

    def test_meta_types(self):
        for kw in ({"scores": None}, {"gates": []}, {"compliance": "YELLOW"}, {"unverified_sources": None}, {"keywords": "费用"}, {"candidates": 3}):
            self.m(**kw); self.bad("meta.json")
        self.put("meta.json", "[]"); self.bad("meta.json")

    def test_user_override(self):
        s = dict(self.meta["scores"], 反常度=1, 专业度=2)
        self.m(scores=s, total=16); self.bad("选题闸")
        self.m(scores=s, total=16, user_override="就做这个题"); self.bad("用户指定")
        self.put("07_open_questions.md", "- 用户指定：做这个题，总分 16 不到 18，反常度低。"); self.assertEqual(self.lint()[0], 0, self.lint()[1])
        s["合规安全度"] = 3; self.m(scores=s, total=14, user_override="就做这个题"); self.bad("合规安全度")

    def test_override_duration(self):
        self.sub("01_script_douyin.md", "target_seconds: 60", "target_seconds: 66"); self.bad("时长")
        self.m(user_override="要 66 秒"); self.put("07_open_questions.md", "- 用户指定：66 秒。"); self.assertEqual(self.lint()[0], 0, self.lint()[1])

    def test_template_left(self):
        self.sub("05_sources.md", "核验状态：已读原文", "核验状态：已读原文｜待主理人核验｜二手待一手"); self.bad("模板原文")
        self.setUp(); self.sub("05_sources.md", "事实：佣金跟募资额挂钩", "事实：（一句话，脚本里要用的那个说法）"); self.bad("模板原文")
        self.setUp(); self.put("06_compliance.md", ""); self.bad("合规判定")


class Cli(Pack):
    def test_local_wordlist(self):
        r = self.tmp / "ep" / "_rules"; r.mkdir(); self.put("a.md", "这是绝招。" + D)
        put = lambda t: (r / "wordlists.local.json").write_text(t, encoding="utf-8")
        ok = {"id": "L-1", "level": "ERROR", "rule": "本地", "words": ["绝招"]}
        put(json.dumps({"terms": [ok]})); self.assertEqual(self.cli("scan", self.d / "a.md")[0], 1)
        self.put("a.md", "这是一招。" + D); self.assertEqual(self.cli("scan", self.d / "a.md")[0], 0)
        for x in ('{"terms": [', json.dumps({"terms": [{"id": "x", "words": ["甲"]}]}), json.dumps({"terms": [dict(ok, level="error")]}), json.dumps({"patterns": [{"id": "p", "level": "WARN", "regex": "("}]}),
                  json.dumps({"patterns": [{"id": "p", "level": "WARN", "regex": ""}]})):
            put(x); c, o = self.cli("scan", self.d / "a.md"); self.assertEqual(c, 1, o); self.assertIn("本地词表", o); self.assertNotIn("Traceback", o)
            json.loads(self.cli("scan", self.d / "a.md", "--json")[1])

    def test_file_errors(self):
        self.put("b.bin", "\x00\x01\x02")
        for a in (["scan", self.d / "无.md"], ["scan", self.d / "b.bin"], ["lint", self.d / "无"], ["screen", "--file", self.d / "无.md"], ["screen", "--file"], ["screen"], ["subs", self.d / "无"], ["what"], []):
            c, o = self.cli(*a); self.assertEqual(c, 2, (a, o)); self.assertNotIn("Traceback", o)
        self.put("g.md", "加微信领资料。" + D, "gb18030"); self.assertIn("W-导流", self.cli("scan", self.d / "g.md")[1])
        c, o = self.cli(self.d / "无.md", script="koubo_check.py"); self.assertEqual(c, 2)
        self.put("k.md", "**口播：** 这个事你看，到底为什么呢？", "gb18030"); self.assertNotIn("Traceback", self.cli(self.d / "k.md", script="koubo_check.py")[1])

    def test_screen_log_has_no_client_text(self):
        for a in (["--log", self.tmp / "log"], [f"--log={self.tmp / 'log'}"]):
            c, _ = self.cli("screen", "我们刚接了甲公司，代号青松", *a); self.assertEqual(c, 1)
        t = (self.tmp / "log" / "intercept_log.jsonl").read_text(encoding="utf-8")
        self.assertEqual(len(t.splitlines()), 2); self.assertNotIn("青松", t); self.assertNotIn("甲公司", t); self.assertIn("G1-客户项目", t)
        self.assertEqual(self.cli("screen", "我 們 剛 接 了一家公司")[0], 1)

    def test_subs(self):
        f = load("hkipo_check").split_subs
        for t, keep in (("主板规则第18C.03条写着门槛", "18C.03条"), ("募资1,000万港元以上", "1,000万"), ("晚上18:30截止", "18:30"), ("一家公司（开曼）", "（开曼）"), ("看《上市规则》第18C章", "《上市规则》")):
            self.assertIn(keep, " / ".join(f(t)).replace(" / ", "") if len(f(t)) > 1 else f(t)[0]); self.assertTrue(any(keep in x for x in f(t)), f(t))
        self.assertEqual(f("他说「可以」。"), ["他说「可以」"]); self.assertEqual(f("（只看这一条）"), ["只看这一条"])
        self.assertEqual("".join(f("甲,乙.丙")), "甲乙丙")


class Words(unittest.TestCase):
    def test_words(self):
        k = load("hkipo_check"); w = k.load_words()
        lv = lambda t: {h[1] for h in k.scan_text(t, w, "", True) if h[0] == "ERROR"}
        for t in ("我们所说的红筹", "我们所有人都要签字", "占成本所有项目的三成", "投行和律所谁先进场", "你得先请律所，再请会计师", "保荐人和律师事务所各管一段", "递表不一定会上市", "这不一定能过", "创始人百分百持股的开曼公司",
                  "费用可能翻倍", "监管集中港交所审核", "其中港股占一半", "老板问：我是先找律师还是先找券商", "(2023)年度的收入", "规则没有一刀切", "别信那些说稳赚、包过的人", "费用 5000 HKD", "香港律所怎么收费"):
            self.assertFalse(lv(t), (t, lv(t)))
        for t in ("內部消息說的", "買入這隻股", "美國和香港", "加 微信", "稳 了", "稳**了**", "内部\n消息", "01234.hk", "（1234）", "股票代码1234", "股份代号是 1234", "股份代號：1234", "０１２３４．HK", "9988 HK", "二○二三年",
                  "100%能过", "百分之百能过", "本律所", "我们事务所", "我们所在的律所", "我们所去年做了三单", "有没有披露和彻底消失是两回事", "股价要翻倍", "这一定会过", "我是一名律师", "君合律师事务所"):
            self.assertTrue(lv(t), t)

    def test_references_exist(self):
        """references 里写到的本包文件都在；小Lin 三个文件走 method.md 顶上的路径对照"""
        for p in (ROOT / "references").glob("*.md"):
            for x in re.findall(r"`((?:references|assets|scripts)/[\w./-]+\.\w+)`", p.read_text(encoding="utf-8")):
                self.assertTrue((ROOT / x).exists(), (p.name, x))
        self.assertIn("路径对照", (ROOT / "references/xiaolin/method.md").read_text(encoding="utf-8"))


class Weekly(unittest.TestCase):
    def setUp(self):
        self.w = load("weekly"); self.w.TODAY = dt.date(2026, 1, 5); self.w.SINCE = dt.date(2025, 12, 26)

    def test_sfc_cross_year(self):
        def get(url, data=None):
            d = {2026: ["2026-01-02"], 2025: ["2025-12-30", "2025-12-01"]}[data["year"]] if data["pageNo"] == 0 else []
            return json.dumps({"items": [{"issueDate": x + "T00:00", "title": "t" + x, "newsRefNo": "1"} for x in d]})
        self.w.get = get
        rows, err, short = self.w.run(self.w.sfc)
        self.assertEqual([str(r[0]) for r in rows], ["2026-01-02", "2025-12-30"]); self.assertIsNone(err)

    def test_changed_page_is_not_silence(self):
        self.w.get = lambda *a, **k: "<html>请稍候</html>"
        for f in (lambda: self.w.hkex("x"), self.w.csrc):
            self.assertIn("一条都没认出来", self.w.run(f)[1])

    def test_truncated_page(self):
        self.w.get = lambda *a, **k: '<a href="/News/x/2026/260103news">a long enough title</a>'
        rows, err, short = self.w.run(lambda: self.w.hkex("x"))
        self.assertEqual(len(rows), 1); self.assertIsNone(err); self.assertIn("2026-01-03", short)


if __name__ == "__main__":
    unittest.main()
