"""Independent synthetic regression cases for field extraction, ID policy and rollout checks."""
from datetime import date
from io import BytesIO
from unittest import TestCase
from zipfile import ZipFile

from tools.market_boards import parse, posted
from tools.market_collect import public_url,market_key
from tools.market_snapshot import record
from tools.market_rules import limits_for
from tools.check_deployment import address, verify
from tools.build_portable import classroom
from workbench.matcher import Ranker

COMPANY="普渡机器人"
URL="https://pudutech.zhiye.com/intern/detail?jobAdId=12345678-1234-1234-1234-1234567890ab"
DATE=date(2026,12,20)
TEXT="相机实习生\n实习生招聘\n深圳市\n2026-12-19 发布\n工作职责\n用 Python 分析标定数据，整合项目文档。\n任职资格\n本科及以上学历，每周工作时间保证三天，实习至少4个月。熟悉 OpenCV。会日语加分。\n立即投递"


class MoreSources(TestCase):
    def test_source_identity(self):
        self.assertTrue(public_url(COMPANY,URL))
        for url in [URL+"&next=me",URL.replace("https","http"),URL.replace("pudutech","other"),URL+"#back"]:
            self.assertFalse(public_url(COMPANY,url))
        self.assertRegex(market_key(COMPANY,URL),r"^m91\d{20}$")
        self.assertNotEqual(market_key(COMPANY,URL),market_key(COMPANY,URL[:-1]+"e"))

    def test_date_and_state(self):
        self.assertEqual(posted("2026-12-10 发布",DATE),"2026-12-10")
        for t in ("2026-12-21 发布","2025-12-08 发布","2026-13-15 发布","暂无日期"):
            self.assertFalse(posted(t,DATE))
        for t in (TEXT.replace("深圳","上海"),TEXT.replace("立即投递","已关闭"),"已下线"+TEXT,TEXT.replace("相机","算法")):
            self.assertIsNone(parse(COMPANY,"相机实习生",URL,t,DATE))

    def test_channel_and_limits(self):
        j=record(parse(COMPANY,"相机实习生(J00012)",URL,TEXT,DATE),DATE.isoformat())
        self.assertEqual((j["published"],j["degree"],j["days"],j["months"]),("2026-12-19",2,3,4))
        self.assertIn("OpenCV",j["required"])
        self.assertIn("日语",j["bonus"])
        self.assertNotIn("整合项目文档",str(j))
        # Use observation time from the execution day for the live ranker's TTL calculation.
        from tools.market_collect import CHINA
        from datetime import datetime
        j["seen"]=datetime.now(CHINA).date().isoformat()
        ranker=Ranker([j])
        for n,expected in [(3,0),(4,1),(0,1)]:
            self.assertEqual(ranker.search("Python",dict(source="market",mode="strict",months=n),[])["total"],expected)

    def test_cohorts_and_conversion(self):
        for body in ("27或者28届在校生","2027年或2028年毕业的同学","2027/2028年毕业"):
            self.assertEqual(limits_for("实习生",body,True)[0].years,{2027,2028})
        self.assertFalse(limits_for("算法实习生（27届有转正机会）","28届优先",True)[0].years)
        self.assertEqual(limits_for("开发实习生","仅限27届，提供转正机会",True)[0].years,{2027})
        self.assertIn(2029,limits_for("实习","2027年及以后毕业的同学",True)[0].years)

    def test_duration_and_preference(self):
        for t in ("至少连续实习三个月","保证连续3个月的实习时间","在岗要求3个月以上","实习3-6个月"):
            self.assertEqual(limits_for("实习",t,True)[1],3,t)
        for t in ("实习三个月优先","实习时长6个月可协商","曾实习6个月","项目周期6个月","实习6个月；实习3个月","在岗3个月以内"):
            self.assertEqual(limits_for("实习",t,True)[1],0,t)
        info,months,_,meta=limits_for("实习","每周工作5天优先。实习3个月可协商。本科及以上学历优先。",True)
        self.assertEqual((info.days,months,info.degree),(0,0,0))
        self.assertEqual(len(meta["unknown"]),4)
        self.assertTrue(all(t["kind"]=="偏好" for t in meta["items"]))

    def test_compound_requirements(self):
        info,_,_,desc=limits_for("实习生","本科高年级或硕士在读",True)
        self.assertEqual(info.degree,2)
        self.assertTrue(any(t['label']=="本科年级" for t in desc["items"]))
        self.assertFalse(limits_for("实习生","本科高年级或硕士在读优先",True)[0].degree)
        for text,n in [("至少保证三个月每周4-5天实习时间",3),("实习时间：最少5个月",5),
                       ("需保证至少5-6个月实习时间",5),("可稳定实习5–6个月",5),
                       ("连续实习2个月及以上（有转正意向者优先）",2),
                       ("至少保证三个月每周4-5天实习时间者优先",0),("实习三个月（可协商）",0)]:
            self.assertEqual(limits_for("实习生",text,True)[1],n,text)

    def test_public_exercise(self):
        f=classroom()
        self.assertNotIn("model",f)
        self.assertTrue(f["exampleOnly"] and all(j["exampleOnly"] and not j["url"] for j in f["jobs"]))

    def test_rollout_bytes(self):
        for u in ("http://a.example", "https://user:p@a.example", "https://127.0.0.1","https://abc.chatgpt.site", "https://a.example/?key=value"):
            with self.assertRaises(ValueError):address(u)
        target=BytesIO()
        with ZipFile(target,"w") as f:
            f.writestr("index.html",b"home")
            f.writestr("app.js",b"code")
        served={"https://lab.example/z/":b"home","https://lab.example/z/app.js":b"code"}
        self.assertEqual(verify("https://lab.example/z",target,lambda url,n:served[url]),"https://lab.example/z/")
        with self.assertRaises(ValueError):verify("https://lab.example/z",target,lambda url,n:b"deny")
