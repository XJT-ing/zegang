"""Unseen synthetic phrasing for the desk. No frozen labels are used by the rules."""
import unittest

from workbench.conditions import employment, extract, parse_intent, task_text
from workbench.matcher import Ranker
from workbench.__main__ import inputs


def vacancy(index, need="", body="负责嵌入式固件开发及串口调试。", **extra):
    item = dict(id=f"u{index}", group=index, company=f"示例{index}", title="嵌入式实习生",
                source="import", location="深圳", description=body, requirements=need, end="")
    return {**item, **extra}


class Evidence(unittest.TestCase):
    def test_alternative_degrees_and_priorities(self):
        for text, minimum in [
            ("学历和专业：工业视觉或模式识别相关方向博士", 4),
            ("自动化与信号处理等专业的博士和优秀硕士", 3),
            ("本科、研究生在读", 2), ("在读本科生或研究生", 2), ("学历：硕士及以上，博士优先", 3),
            ("导师简介：张教授，博士，毕业于示例大学。", 0),
            ("研究生录取通知书持有人优先", 0), ("学历不限，硕士优先", 0),
            ("实习补贴：本科1500元，硕士2000元", 0), ("本科及以上学历；硕士及以上学历", 0)
        ]:
            with self.subTest(need=text):
                self.assertEqual(extract(vacancy(1, text)).degree, minimum)

    def test_weekly_ranges_and_preference(self):
        for text, minimum in [
            ("每周至少线下实习三天", 3), ("一周可以保证出勤四天以上", 4),
            ("每周线下到岗3-5天", 3), ("每周出勤４天半", 4.5), ("3.5天/周", 3.5),
            ("每周到岗5天者优先", 0), ("每周三天可协商", 0), ("每周不超过3天", 0),
            ("实习期为五个月", 0), ("每周至少四天；每周工作五天", 0)
        ]:
            with self.subTest(need=text):
                self.assertEqual(extract(vacancy(1, text)).days, minimum)

    def test_metadata_cannot_override_body(self):
        field = "详情页标注（具体资格以正文为准）：\n每周出勤：5天/周"
        observed = extract(vacancy(1, field))
        self.assertEqual((observed.days, observed.detail_days), (0, 5))
        hard, check = observed.compare(2, 3, 2027)
        self.assertFalse(hard)
        self.assertTrue(check)
        self.assertFalse(extract(vacancy(1, field, "每周出勤5天者优先")).detail_days)
        self.assertEqual(extract(vacancy(1, field, "每周至少到岗3天")).days, 3)

    def test_cohort_is_not_a_date_or_a_soft_preference(self):
        for text, years in [
            ("招收2027届及以后毕业生", (2027, 2028, 2029)), ("2027-2028届在读", (2027, 2028)),
            ("2026届、2028届本科生", (2026, 2028)), ("面向27届应届生", (2027,)),
            ("2027届优先", ()), ("截止日期为 2027 年 6 月", ()), ("参加2027届大赛", ())
        ]:
            with self.subTest(need=text):
                seen = extract(vacancy(1, text)).years
                self.assertEqual(tuple(y for y in range(2026, 2030) if y in seen), years)

    def test_original_quotes_and_tasks(self):
        s = "202７ 届 本科及以上。每周 4 天者优先。"
        x = extract(vacancy(1, s))
        self.assertEqual(x.degree, 2)
        self.assertTrue(all(f.quote in s for f in x.findings))
        raw = "日常实习：面向全体在校生。团队介绍：一段宣传。 1、用 C++ 调试 STM32，性能提高 20%。"
        self.assertEqual(task_text(raw), "1、用 C++ 调试 STM32，性能提高 20%。")
        self.assertNotIn("2027", task_text("电子信息，2027 届。使用 I2C。"))

    def test_role_context(self):
        for title, text, result in [
            ("固件研发", "有三年全职硬件测试工作经验；具备实习经历者优先。", "待核实"),
            ("工业设计", "需全职从业经验，提供带教。", "待核实"),
            ("研发岗位", "可全职实习，优秀者转为正式员工。", "实习"),
            ("嵌入式实习生", "参与实习生项目，有转全职岗位的机会。", "实习"),
            ("全职工程师", "有芯片实习经验优先。", "全职"),
            ("测试岗", "用工性质：全职", "全职"),
            ("测试岗", "可全职到岗", "待核实")
        ]:
            with self.subTest(need=text):
                self.assertEqual(employment(vacancy(1, text, title=title))[0], result)


class DeskSearch(unittest.TestCase):
    def setUp(self):
        self.r = Ranker([])
        self.p = dict(direction="嵌入式", city="深圳", year=2027, degree="本科", days=3,
                      mode="strict", source="import")
        self.jobs = [vacancy(1, "每周至少5天"), vacancy(2, "每周5天者优先"), vacancy(3),
                     vacancy(4, "仅限2028届"), vacancy(5, "相关方向博士"), vacancy(6, "仅招2027届本科及以上学历，每周至少三天")]

    def test_no_resume_and_editable_conditions(self):
        p = parse_intent("深圳，2027 届本科，想做嵌入式，每周最多三天，做过 STM32 小车")
        self.assertEqual(p, {k: self.p[k] for k in ("direction", "city", "degree", "days", "year")})
        result = self.r.search("", self.p, self.jobs)
        self.assertEqual({x["id"] for x in result["jobs"]}, {"u2", "u3", "u6"})
        self.assertTrue(all(not x["matched"] and not x["evidence"] for x in result["jobs"]))
        again = self.r.search("", {**self.p, "days": 5}, self.jobs)
        self.assertEqual({x["id"] for x in again["jobs"]}, {"u1", "u2", "u3", "u6"})
        self.assertEqual(next(x for x in again["jobs"] if x["id"] == "u6")["conditions"]["status"], "已填条件相符")

    def test_high_text_match_never_overrides_conflict(self):
        jobs = [vacancy(1, "相关方向博士，每周至少五天", "Python 编写嵌入式固件"),
                vacancy(2, body="实习期间负责基础辅助工作", title="硬件开发"),
                vacancy(3, end="2020-01-01")]
        items = self.r.search("Python 编写嵌入式固件", {**self.p, "mode":"smart"}, jobs)["jobs"]
        self.assertEqual([j["id"] for j in items], ["u2", "u1", "u3"])
        self.assertEqual(items[1]["conditions"]["status"], "条件冲突")
        self.assertTrue(items[1]["conditions"]["items"])

    def test_query_validation(self):
        base = dict(preferences=self.p, imported=[])
        self.assertEqual(inputs(base)[0], "")
        for year in (-1, True, 17, 10000, "2027"):
            with self.assertRaises(ValueError):
                inputs(dict(base, preferences={**self.p, "year": year}))
        with self.assertRaises(ValueError):
            inputs(dict(base, preferences=dict(direction="", degree="", city="", days=0,
                                               mode="smart", source="all")))

    def test_guard_is_shared_and_original_policy_is_replayable(self):
        from workbench.transfer import BUNDLE, SharedRanker
        from workbench.matcher import METHODS
        if not BUNDLE.is_file():
            self.skipTest("先生成迁移模型包")
        shared = SharedRanker()
        p = {**self.p, "mode": "smart", "strategy": "shared"}
        rows = Ranker([], shared).search("", p, self.jobs)["jobs"]
        for method in METHODS:
            order = sorted(rows, key=lambda j: j["comparison"]["ranks"][method])
            self.assertEqual({j["id"] for j in order[-3:]}, {"u1", "u4", "u5"})
        old = Ranker([], shared, policy="v1").search("", p, self.jobs)["jobs"]
        self.assertFalse(any("conditions" in j for j in old))


class Study(unittest.TestCase):
    def test_rrf_never_promotes_a_known_conflict(self):
        from tools.semantic_study import orderings
        keys = [str(i) for i in range(10)]
        result = orderings(keys, dict(zip(keys, range(10))), keys, {"9"})
        self.assertEqual(result["bge"][0], "9")
        self.assertEqual(result["bge_guard"][-1], "9")
        self.assertEqual(result["rrf"][-1], "9")
        with self.assertRaises(ValueError):
            orderings(keys, {}, keys[:-1], set())
