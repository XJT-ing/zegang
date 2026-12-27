"""Read-only integration checks against the local 2026-12-25 validation archive."""
from contextlib import redirect_stdout
from http.client import HTTPConnection
from io import StringIO
import json
from pathlib import Path
from threading import Thread
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from scipy.special import expit


ROOT = Path(__file__).resolve().parents[1]
RUN = "tuning-20261225"
FROZEN = ROOT / "results/history-v2" / RUN / "frozen"
LOCAL = (FROZEN / "manifest.json").is_file()
if LOCAL:
    from prediction_lab import engine as E, archive, server
    from tools import history_data as D, tuning_models as T

DEFAULT = "0800110000"
RAISE = "1000115000"
CODES = ("LR01", "DT02", "RF02", "GB10")
TOL = 1e-6


@unittest.skipUnless(LOCAL, "需要本机 2026-12-25 验证存档")
class PredictionLabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Disallow unexpected tables even if a future version of the lab tries to open them.
        allowed = {FROZEN / "validation_scores.parquet", ROOT / "Dataset/features/validation.parquet"}
        reader = pd.read_parquet

        def validation_only(path, *args, **kwargs):
            if Path(path) not in allowed:
                raise AssertionError("读取了白名单之外的表")
            return reader(path, *args, **kwargs)

        with patch.object(pd, "read_parquet", side_effect=validation_only) as reads:
            cls.lab = E.Lab()
            assert reads.call_count == 2
        cls.http = server.make_server(cls.lab)
        cls.thread = Thread(target=cls.http.serve_forever, daemon=True)
        cls.thread.start()
        cls.host, cls.port = cls.http.server_address
        cls.origin = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()
        cls.thread.join(3)

    def api(self, path, data=None, status=200, **headers):
        conn = HTTPConnection(self.host, self.port, timeout=5)
        h = {"Content-Type": "application/json", "Origin": self.origin, "X-Lab": "local", **headers}
        try:
            conn.request("GET" if data is None else "POST", path,
                         None if data is None else json.dumps(data).encode(), h)
            response = conn.getresponse()
            body = response.read()
            self.assertEqual(response.status, status, path)
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            if response.getheader("Content-Type").startswith("application/json"):
                return json.loads(body)
            return body.decode()
        finally:
            conn.close()

    def test_two_job_table_and_ranks(self):
        r = self.lab.compare("硕士", DEFAULT)
        rows = r["original"]["jobs"] + r["current"]["jobs"]
        scores = [[job["models"][k]["score"] for job in rows] for k in CODES]
        np.testing.assert_allclose(scores, [
            [.758582, .684111, .815779, .666873], [.147866]*4,
            [.157892, .174536, .208971, .173416], [.157148, .169213, .210409, .173170]
        ], atol=TOL, rtol=0)
        self.assertTrue(all(j["models"][k]["positive"] for j in rows for k in CODES))
        self.assertEqual(r["original"]["order"], dict(LR01="A", DT02="tie", RF02="B", GB10="B"))
        self.assertEqual(r["current"]["order"], dict(LR01="A", DT02="tie", RF02="A", GB10="A"))
        self.assertEqual([c["changed"] for c in r["changes"]], [["degree_gap","degree_low"],["degree_gap"]])

    def test_tree_paths_and_forest_counts(self):
        r = self.lab.compare("硕士", DEFAULT)
        before, after = [r[k]["jobs"][0] for k in ("original", "current")]
        self.assertEqual(before["path"], after["path"])
        self.assertEqual([n["feature"] for n in after["path"]],
                         ["exp_body96", "career_years", "salary_min_log", "pay_overlap"])
        change = r["changes"][0]
        self.assertEqual([change[k] for k in ("up","same","down")], [80,62,18])
        raw = np.subtract(after["trees"], before["trees"])
        np.testing.assert_array_equal(np.sign(raw), change["direction"])
        self.assertEqual(len(raw), 160)
        self.assertAlmostEqual(raw.mean(), .051079, delta=TOL)
        self.assertAlmostEqual(np.mean(after["trees"]), after["models"]["RF02"]["score"], delta=TOL)

    def test_pay_boundary_equal_cut_and_reset(self):
        r = self.lab.compare("本科", RAISE)
        self.assertEqual(r["changes"][0]["changed"], ["pay_overlap","pay_low","pay_shortfall"])
        self.assertEqual(r["changes"][1]["changed"], [])
        point = r["current"]["jobs"][0]["models"]["DT02"]
        self.assertEqual(point["score"], point["cut"])
        self.assertTrue(point["positive"])
        self.assertFalse(self.lab._point("DT02", np.nextafter(point["cut"], 0.))["positive"])
        self.assertEqual(self.lab.compare("本科", DEFAULT)["current"], r["original"])

    def test_all_options_against_original_replay(self):
        records, features, max_error = [], [], 0.
        with redirect_stdout(StringIO()):
            for degree in E.DEGREES:
                for pay in E.PAYS:
                    r = self.lab.compare(degree, pay)
                    for job in r["current"]["jobs"]:
                        records.append(job)
                        self.assertEqual(len(job["features"]), 35)
                        features.append(job["features"])
                        gb = job["gb"]
                        self.assertEqual(len(gb["terms"]), 35)
                        raw = gb["base"] + sum(gb["terms"])
                        max_error = max(max_error, abs(raw-gb["raw"]),
                                        abs(expit(raw) - job["models"]["GB10"]["score"]))
        x = pd.DataFrame(features, columns=D.FULL, dtype="float32")
        manifest = json.loads((FROZEN/"manifest.json").read_text(encoding="utf8"))
        for k in CODES:
            spec = manifest["models"][k]
            ref = T.replay(ROOT/spec["file"], x)
            score = np.array([j["models"][k]["score"] for j in records])
            max_error = max(max_error, float(np.max(abs(ref-score))))
            np.testing.assert_array_equal(ref >= spec["threshold"],
                                          [j["models"][k]["positive"] for j in records])
        self.assertLessEqual(max_error, TOL)
        print(f"全选项 {len(features)} 行，四模型与 GB10 还原最大误差 {max_error:.4e}")

    def test_live_shap_and_unknowns(self):
        r = self.lab.compare("硕士", DEFAULT)
        a,b = (r[k]["jobs"][0]["gb"] for k in ("original","current"))
        self.assertAlmostEqual(b["raw"]-a["raw"], .357138, delta=TOL)
        diff = np.subtract(b["terms"], a["terms"])
        self.assertAlmostEqual(diff[D.FULL.index("degree_gap")], .327042, delta=TOL)
        for item in self.lab.compare("未知","未知")["current"]["jobs"]:
            x = dict(zip(D.FULL, item["features"]))
            self.assertEqual((x["degree_unknown"], x["pay_unknown"]), (1, 1))
            self.assertEqual((x["degree_low"], x["pay_low"], x["pay_overlap"]), (0, 0, 0))

    def predict_one(self, deck=None, code="01"):
        if deck is None:
            deck = self.api("/api/preview", {})["deck"]
        return self.api("/api/predict", dict(deck=deck,code=code))

    def test_six_keys_labels_and_four_model_replay(self):
        # Independently map public scores back to the six locked rows. Never export an ID.
        files = FROZEN.parent / "explanation-rf02-v1"
        records = json.loads((files/"cases.json").read_text(encoding="utf8"))["cases"]
        manifest = json.loads((FROZEN/"manifest.json").read_text(encoding="utf8"))
        scores = pd.read_parquet(FROZEN/"validation_scores.parquet",columns=D.KEYS+["delivered",*CODES])
        keys = scores[D.KEYS]
        ordered = list(records.values())
        indices = [case["position"] for case in ordered]
        self.assertEqual(len(set(indices)),6)
        frame = D.cached("validation",keys).iloc[indices].reset_index(drop=True)
        by_score = {scores.at[i,"RF02"]: row for row,i in enumerate(indices)}
        self.assertEqual(len(by_score),6)
        predictions = {k:T.replay(ROOT/manifest["models"][k]["file"],frame) for k in CODES}
        preview = self.api("/api/preview",{})
        found = set()
        errors = []
        for card in preview["samples"]:
            pt = self.predict_one(preview["deck"],card["code"])
            model = pt["models"]
            score = model["RF02"]["score"]
            row = by_score[min(by_score,key=lambda v:abs(v-score))]
            found.add(row)
            idx, ref = indices[row],ordered[row]
            self.assertEqual(ref["key_sha256"],D.fingerprint(keys.iloc[[idx]]))
            np.testing.assert_array_equal(frame.iloc[row],ref["x"])
            ans = self.api("/api/reveal",dict(ticket=pt["ticket"]))
            self.assertEqual(ans["delivered"],bool(scores.at[idx,"delivered"]))
            self.assertEqual(ans["rf"]["terms"],ref["phi"])
            self.assertEqual(ans["rf"]["base"],ref["base"])
            errors.append(abs(ref["base"]+sum(ref["phi"])-score))
            for k in CODES:
                p = model[k]
                errors.extend([abs(p["score"]-scores.at[idx,k]),abs(p["score"]-predictions[k][row])])
                self.assertEqual(p["cut"],manifest["models"][k]["threshold"])
                self.assertEqual(p["positive"],bool(scores.at[idx,k]>=p["cut"]))
        self.assertEqual(found,set(range(6)))
        self.assertLessEqual(max(errors),TOL)
        print(f"六例四模型和 RF02 归档最大误差 {max(errors):.4e}")

    def test_batch_is_blind_and_pair_adds_up(self):
        deck = self.api("/api/preview",{})["deck"]
        batch = self.api("/api/predict-all",dict(deck=deck))
        self.assertEqual(set(batch),{"models","ticket"})
        self.assertEqual(len(batch["models"]),6)
        self.assertNotRegex(str(batch),r"'(delivered|answer|label|rank|higher|comparison|correct|position|TP|FN|FP|TN)'")
        self.api("/api/reveal",dict(ticket=deck),409)
        result = self.api("/api/reveal",dict(ticket=batch["ticket"]))
        self.api("/api/reveal",dict(ticket=batch["ticket"]),409)
        self.assertNotRegex(str(result),r"jd_no|user_id|position|key_sha256|experience|job_description")
        diff=result["comparison"]
        self.assertEqual((diff["count"],diff["ranks"]),(290,[9,38]))
        left,right=diff["codes"]
        answers=result["answers"]
        self.assertFalse(answers[left]["delivered"])
        self.assertTrue(answers[right]["delivered"])
        for code in diff["codes"]:
            self.assertTrue(batch["models"][code]["RF02"]["positive"])
        np.testing.assert_allclose(np.subtract(answers[left]["rf"]["terms"],answers[right]["rf"]["terms"]),
                                   diff["terms"],atol=1e-12,rtol=0)
        scores = batch["models"]
        expected_gap = scores[left]["RF02"]["score"] - scores[right]["RF02"]["score"]
        self.assertAlmostEqual(diff["gap"], expected_gap, delta=1e-12)
        self.assertAlmostEqual(sum(diff["terms"]),diff["gap"],delta=1e-12)
        classification = {(answers[k]["delivered"],batch["models"][k]["RF02"]["positive"])
                          for k in answers if k not in diff["codes"]}
        self.assertEqual(classification,{(True,True),(False,False),(True,False),(False,True)})

    def test_neutral_decks_and_isolation(self):
        # Force two different shuffles to prove indices have no fixed semantic mapping.
        with patch.object(server.secrets.SystemRandom,"shuffle",lambda self,items:None):
            first = self.api("/api/preview",{})
        with patch.object(server.secrets.SystemRandom,"shuffle",lambda self,items:items.reverse()):
            second = self.api("/api/preview",{})
        self.assertNotEqual(first["deck"],second["deck"])
        codes=[s["code"] for s in first["samples"]]
        self.assertEqual(codes,["01","02","03","04","05","06"])
        self.assertEqual(first["samples"][0]["facts"],second["samples"][-1]["facts"])
        p=self.predict_one(first["deck"])
        q=self.predict_one(second["deck"],code="06")
        self.assertEqual(p["models"],q["models"])
        for bad in ("FN","FP","higher","delivered","07","0"):
            self.api("/api/predict",dict(deck=first["deck"],code=bad),409)
        self.api("/api/predict",{},400)
        self.api("/api/predict-all",dict(deck=first["deck"],label="1"),400)
        self.api("/api/reveal",dict(ticket=p["ticket"],code="02"),409)
        revealed=self.api("/api/reveal",dict(ticket=p["ticket"]))
        self.assertEqual(set(revealed),{"delivered","rf"})
        self.assertEqual(set(revealed["rf"]),{"base","terms","raw","restored","error"})

    def test_experiment_totals_intervals_and_shap(self):
        view=self.api("/api/study",{})
        self.assertEqual(set(view),{"overview","models","importance"})
        self.assertNotRegex(str(view),r"user_id|jd_no|position'|key_sha256|delivered|higher|cases")
        self.assertEqual(len(view["importance"]),35)
        self.assertEqual(max(view["importance"], key=view["importance"].get),"exp_body96")
        parts=view["overview"]["parts"]
        self.assertEqual(sum(row[0] for row in parts.values()),4495)
        self.assertEqual(sum(row[1] for row in parts.values()),473034)
        for row in parts.values():
            self.assertEqual(sum(row[2:]),row[1])
        m=view["models"]
        self.assertEqual((len(m["trials"]),len(m["test"]),len(m["pairs"])),(31,11,5))
        self.assertEqual(m["choices"],{"LR":"LR01","DT":"DT02","RF":"RF02","GB":"GB10"})
        self.assertAlmostEqual(m["weights"]["N3"][1]/m["weights"]["N3"][2],4.)
        for k,expected in {
            "auc":[[.006620,.001517,.012242],[.005056,-.000577,.010953]],
            "ndcg10":[[.006461,-.002439,.015140],[-.001867,-.012110,.008329]]
        }.items():
            for split,values in zip(("validation","test"),expected):
                row=m["pairs"][k][split]
                self.assertAlmostEqual(row["delta"],m[split]["RF02"][k]-m[split]["TREE"][k],delta=1e-12)
                np.testing.assert_allclose([row[key] for key in ("delta","low","high")],values,atol=TOL,rtol=0)
        for metric in m["pairs"].values():
            self.assertLess(metric["test"]["low"],0)
            self.assertGreater(metric["test"]["high"],0)

    def test_historical_table_and_archive_additivity(self):
        # Keep individual prediction scores in the verified local validation archive.
        files = archive.read(archive.RF/"final_checks.json",archive.REVIEW_HASH)["local_sha256"]
        path = archive.RF/"cases.json"
        case = archive.read(path,files[archive.name(path)])["cases"]["FN"]
        locked = archive.read(FROZEN/"manifest.json",archive.FROZEN_HASH)
        table = pd.read_parquet(FROZEN/"validation_scores.parquet",columns=list(CODES))
        row = table.iloc[case["position"]]
        expected = [[row[k],locked["models"][k]["threshold"]] for k in CODES]
        deck = self.api("/api/preview", {})
        runs = [self.predict_one(deck["deck"],card["code"]) for card in deck["samples"]]
        p = next(r for r in runs if abs(r["models"]["RF02"]["score"]-case["score"])<TOL)
        np.testing.assert_allclose([[p["models"][k][x] for x in ("score","cut")] for k in CODES],
                                   expected, atol=TOL, rtol=0)
        self.assertEqual([p["models"][k]["positive"] for k in CODES],[True,False,False,False])
        ans = self.api("/api/reveal", dict(ticket=p["ticket"]))
        self.assertTrue(ans["delivered"])
        rf = ans["rf"]
        self.assertEqual(len(rf["terms"]),35)
        gap = abs(rf["base"]+sum(rf["terms"])-p["models"]["RF02"]["score"])
        self.assertLessEqual(gap,TOL)
        np.testing.assert_allclose(rf["terms"],case["phi"],atol=TOL,rtol=0)
        print(f"归档 RF02 还原误差 {gap:.4e}")

    def test_no_answer_before_explicit_reveal(self):
        self.api("/api/reveal", {},409)
        self.api("/api/reveal", dict(ticket="unknown"),409)
        profile = self.api("/api/preview", {})
        self.assertEqual(set(profile), {"deck","samples"})
        for card in profile["samples"]:
            self.assertEqual(set(card), {"code","facts"})
            self.assertEqual(set(card["facts"]), {"city","role","degreeOk","yearsOk","payBelow","experience"})
            self.assertTrue(all(v is None or isinstance(v,bool) for v in card["facts"].values()))
        p = self.predict_one(profile["deck"])
        self.assertEqual(set(p), {"ticket","models"})
        self.assertEqual(tuple(p["models"]), CODES)
        for item in p["models"].values():
            self.assertEqual(set(item), {"score","cut","positive"})
        for message in (self.api("/api/setup",{}), profile, p, self.api("/")):
            self.assertNotRegex(str(message),r"'delivered'|'correct'|key_sha256|user_id|jd_no|已投递|漏判")
        self.api("/api/reveal", dict(ticket=p["ticket"]))
        self.api("/api/reveal", dict(ticket=p["ticket"]),409)

    def test_abandon_and_expiry(self):
        ticket = self.predict_one()["ticket"]
        self.api("/api/discard", dict(ticket=ticket))
        self.api("/api/reveal", dict(ticket=ticket),409)
        other = self.predict_one()["ticket"]
        self.assertNotEqual(ticket, other)
        with patch.object(server.time, "monotonic", return_value=1e12):
            self.api("/api/reveal", dict(ticket=other),409)

    def test_input_whitelist_and_validation_only(self):
        for data in ({"degree":"高中","pay":DEFAULT},{"degree":"本科","pay":"1"},
                     {"degree":"硕士","pay":DEFAULT,"degree_low":"0"},[],{"pay":None}):
            self.api("/api/compare",data,400)
        self.api("/api/preview", {"split":"test"},400)
        self.api("/api/predict", {"position":"0"},400)
        result = self.api("/api/compare", {"degree":"硕士","pay":DEFAULT})
        self.assertNotRegex(str(result), r"ticket|delivered|user_id|jd_no")
        self.assertEqual(result["current"]["order"]["RF02"],"A")

    def test_loopback_and_static_boundary(self):
        self.assertEqual(self.host,"127.0.0.1")
        self.api("/",status=403,Host="invalid.local")
        self.api("/api/predict",{},403,Origin="null")
        self.api("/api/preview",{},403,**{"X-Lab":"other"})
        for path in ["/api/reveal","/index.html","/results/","/models/history-v1.json.gz","/../README.md"]:
            self.api(path,status=404)
        for path in server.ASSETS:
            self.assertTrue(self.api(path))

    def test_whole_validation_replay(self):
        """This extended check is offline and never part of the browser's API."""
        manifest = archive.read(FROZEN/"manifest.json",archive.FROZEN_HASH)
        models = manifest["models"]
        self.assertEqual(len(models),11)
        rows = pd.read_parquet(FROZEN/"validation_scores.parquet",columns=[*D.KEYS,"delivered",*models])
        self.assertEqual(D.fingerprint(rows[D.KEYS+["delivered"]]),manifest["validation_sha256"])
        x = D.cached("validation",rows[D.KEYS])
        self.assertEqual(x.shape,(72894,35))
        max_error = 0.
        for key,spec in models.items():
            p = archive.checked(ROOT/spec["file"],spec["sha256"])
            if spec["format"]=="bundle":
                pred = T.H.predict(E.diagnostics.numeric(p)["models"][key],x)
            else:
                pred = T.replay(p,x)
            ref = rows[key].to_numpy()
            np.testing.assert_allclose(pred, ref, atol=TOL, rtol=0)
            np.testing.assert_array_equal(pred>=spec["threshold"],ref>=spec["threshold"])
            max_error = max(max_error,float(np.max(abs(pred-ref))))
        print(f"完整验证集 11 × {len(x)} 分数最大误差 {max_error:.4e}，判断差异 0")
        for code,archive_file in (("RF02",archive.RF/"contributions.npz"),
                                  ("GB10",FROZEN.parent/"explanation/boosted.npz")):
            with np.load(archive_file,allow_pickle=False) as source:
                self.assertEqual(list(source["columns"][:35]),D.FULL)
                raw=source["contributions"].sum(axis=1)
                if code=="RF02":
                    restored=raw+float(source["base"].item())
                else:
                    np.testing.assert_allclose(raw,source["raw"],rtol=0,atol=TOL)
                    restored=expit(raw)
                gap = np.max(abs(restored-rows[code].to_numpy()))
                self.assertLessEqual(gap,TOL)
                print(f"完整验证集 {code} 贡献还原最大误差 {gap:.4e}")

    def test_mismatched_hash_fails_closed(self):
        with patch.object(archive, "FROZEN_HASH", "0"*64):
            with self.assertRaisesRegex(ValueError,"存档不符"):
                archive.frozen()
        with self.assertRaises(ValueError):
            E.explanation(0.,np.ones(35),0.,0.,logit=False)


if __name__ == "__main__":
    unittest.main()
