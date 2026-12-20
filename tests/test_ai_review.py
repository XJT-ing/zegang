"""Check the separate AI replay without reading anyone's human evaluation files."""
from copy import deepcopy
import json
import math
import unittest

from tools import ai_review as ai, review_protocol as blind


class AIReference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page, cls.tasks = blind.load_page()
        cls.protocol, cls.tables = ai.load_reference(cls.tasks)
        cls.report = json.loads((ai.OUTPUT/"metrics.json").read_text(encoding="utf8"))

    def test_preserve_blinding_and_separate_provenance(self):
        self.assertFalse(self.report["human_confirmed"])
        self.assertEqual(self.report["protocol"], self.protocol)
        self.assertNotIn(ai.SOURCE, self.page)
        self.assertNotIn("alternative_grade", self.page)
        self.assertNotIn("human_interns", json.dumps(self.report))
        for name, task in self.tasks.items():
            rows = self.tables["match" if name == "match" else "employment"]
            self.assertTrue(all(rows[i["key"]]["source"] == ai.SOURCE for i in task["items"]))
            with self.assertRaises(ValueError):
                blind.validate_task(task, self.report, complete=True)
        self.assertEqual(len(self.report["match"]["rows"]), 30)
        self.assertEqual(len(self.report["employment"]["rows"]), 60)

    def test_invalid_input_rejected(self):
        for match, name, changes in (
            (True, "match", (dict(source="human"), dict(grade=2), dict(alternative_grade=1),
                             dict(grade=True), dict(reason=" "), dict(evidence_text="不存在的引文"))),
            (False, "dev", (dict(degree_quote="无效的学历引文"), dict(internship_type="不适用"),
                            dict(key="other"), dict(days="3"))),
        ):
            item = self.tasks[name]["items"][0]
            row = self.tables["match" if match else "employment"][item["key"]]
            for change in changes:
                with self.subTest(change=change), self.assertRaises(ValueError):
                    ai.validate_rows([{**row, **change}], [item], match=match)

    def test_rank_metrics_recomputed_from_frozen_ai_grades(self):
        data = self.report["match"]
        labels = self.tables["match"]
        for m in ai.METHODS:
            scores, conflicts = [], 0
            for p, methods in data["orders"].items():
                order = methods[m]
                self.assertEqual(set(order), {x["key"] for x in self.tasks["match"]["items"] if x["profile"] == p})
                grades = [labels[k]["grade"] for k in order]
                discounts = [1/math.log2(i+2) for i in range(5)]
                ideal = sorted(grades, reverse=True)
                scores.append(sum(g*w for g, w in zip(grades, discounts)) /
                              sum(g*w for g, w in zip(ideal, discounts)))
                conflicts += sum(labels[k]["conflict"] for k in order[:5])
                self.assertAlmostEqual(data["profiles"][p][m]["ndcg5"], scores[-1])
                self.assertEqual(data["profiles"][p][m]["first_high"], grades.index(2)+1)
            self.assertAlmostEqual(data["overall"][m]["ndcg5"], sum(scores)/3)
            self.assertEqual(data["overall"][m]["conflicts5"], conflicts)

    def test_variant_scores_dont_change_primary_labels(self):
        data = self.report["match"]
        original = deepcopy(self.tables["match"])
        result = ai.sensitivity(original, data["orders"])
        self.assertEqual(original, self.tables["match"])
        self.assertEqual(result, data["sensitivity"])
        self.assertEqual(result["scenarios"], 2**len(result["ambiguous_keys"]))
        for m, r in result["ranges"].items():
            self.assertLessEqual(r["low"], data["overall"][m]["ndcg5"])
            self.assertGreaterEqual(r["high"], data["overall"][m]["ndcg5"])
            self.assertLessEqual(r["above_rule"]+r["below_rule"], result["scenarios"])

    def test_type_groups_denominators_and_subtypes(self):
        emp = self.report["employment"]
        self.assertEqual({r["key"] for r in emp["rows"]}, set(self.tables["employment"]))
        for group, size in ai.STRATA.items():
            rows = [r for r in emp["rows"] if r["group"] == group]
            self.assertEqual(len(rows), size)
            for m, stats in emp["groups"][group].items():
                matrix = stats["matrix"]
                self.assertEqual(sum(sum(row.values()) for row in matrix.values()), size)
                self.assertEqual(stats["correct"], sum(r["employment_type"] == r["predictions"][m][0] for r in rows))
                explicit = sum(r["employment_type"] != "待核实" for r in rows)
                self.assertEqual(stats["explicit"], explicit)
                self.assertEqual(stats["decided"], sum(r["predictions"][m][0] != "待核实" for r in rows))
                joint_errors = [r["key"] for r in rows if r["predictions"][m] !=
                                [r["employment_type"], r["internship_type"]]]
                self.assertEqual(stats["mismatches"], joint_errors)
        self.assertIsNone(ai.agreement([], {}, "title")["explicit_hit_rate"])

    def test_probe_terms_and_diagnostic_separation(self):
        probe = self.report["cohort_probe"]
        self.assertTrue(probe["exploratory"])
        self.assertEqual(set(probe["changes"]), set(self.tables["match"]))
        for r in self.report["match"]["rows"]:
            diagnostic = probe["changes"][r["key"]]
            self.assertAlmostEqual(sum(diagnostic["overlap"].values()), diagnostic["original"], places=6)
            for method in ("text", "shared"):
                model = r["model"][method]
                self.assertAlmostEqual(model["intercept"]+sum(t["contribution"] for t in model["terms"]),
                                       model["logit"], places=6)

    def test_dashboard_cannot_inject_job_markup(self):
        self.assertNotIn("</script><script>fake", ai.render({"title": "</script><script>fake"}))
        html = (ai.OUTPUT/"index.html").read_text(encoding="utf8")
        self.assertEqual(html, ai.render(self.report))
