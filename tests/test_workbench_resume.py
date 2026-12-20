"""All test résumés are created in RAM and contain synthetic data only."""

from io import BytesIO
import unittest
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from workbench.resume import MAX_UPLOAD, _pdf_lines, extract_resume, make_docx


def _pdf(*, blank=False, password=False):
    pdf = PdfWriter()
    page = pdf.add_blank_page(width=300, height=300)
    if not blank:
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 20 200 Td (SQL and Python) Tj ET")
        page.replace_contents(stream)
    if password:
        pdf.encrypt("fictional")
    buf = BytesIO()
    pdf.write(buf)
    return buf.getvalue()


class ResumeTests(unittest.TestCase):
    def test_txt_bom_line_endings(self):
        data = "教育背景\r\n软件工程\r实习经历".encode("utf-8-sig")
        self.assertEqual(extract_resume(data, "base.TXT"), "教育背景\n软件工程\n实习经历")

    def test_docx_merged_cells_and_body_order(self):
        doc = Document()
        doc.add_paragraph("项目经历")
        table = doc.add_table(rows=2, cols=2)
        table.cell(0, 0).merge(table.cell(0, 1)).text = "课程项目"
        table.cell(1, 0).text = "角色"
        table.cell(1, 1).text = "数据分析"
        doc.add_paragraph("专业技能")
        buf = BytesIO()
        doc.save(buf)
        self.assertEqual(
            extract_resume(buf.getvalue(), "cv.docx").splitlines(),
            ["项目经历", "课程项目", "角色", "数据分析", "专业技能"],
        )

    def test_pdf_and_unsupported_pages(self):
        self.assertEqual(extract_resume(_pdf(), "CV.PDF"), "SQL and Python")
        with self.assertRaisesRegex(ValueError, "扫描件"):
            extract_resume(_pdf(blank=True), "CV.PDF")
        with self.assertRaisesRegex(ValueError, "无密码"):
            extract_resume(_pdf(password=True), "CV.PDF")

    def test_pdf_rejoins_wrapped_bullets_only(self):
        intro = "方向 " + "数据分析 " * 9
        bullet = "• " + "分析数据" * 10
        text = intro + "\n个人简介。\n项目经历\n" + bullet + "\n并整理报告。"
        self.assertEqual(_pdf_lines(text), [intro.strip(), "个人简介。", "项目经历", bullet + "并整理报告。"])

    def test_invalid_or_oversized_upload(self):
        for name, data in (
            ("cv.doc", b"x"), ("cv.docx", b"not a document"),
            ("cv.pdf", b"plain text"), ("cv.txt", b"\0data"),
            ("cv.txt", b"\xff"), ("cv.txt", b"  \n"), ("cv.txt", b""),
            ("cv.txt", b"x" * (MAX_UPLOAD + 1)),
        ):
            with self.subTest(filename=name), self.assertRaises(ValueError):
                extract_resume(data, name)

    def test_docx_rejects_oversized_body_and_entities(self):
        for payload in (b"a" * (MAX_UPLOAD + 1), b"<!DOCTYPE doc><a/>"):
            buf = BytesIO()
            with ZipFile(buf, "w", ZIP_DEFLATED) as archive:
                archive.writestr("word/document.xml", payload)
            self.assertLess(len(buf.getvalue()), 20_000)
            with self.assertRaisesRegex(ValueError, "Word 正文结构"):
                extract_resume(buf.getvalue(), "CV.docx")

    def test_one_docx_per_job_only_confirmed_evidence(self):
        text = "测试同学\nstudent@example.org\n科研与项目经历\n• 完成课程分析。\n专业技能\nPython"
        team_a = make_docx(text, "开发实习生", "甲公司", ["编写单元测试。", "", "编写单元测试。"])
        team_b = make_docx(text, "数据实习生", "乙公司", [])
        a = extract_resume(team_a, "a.docx")
        b = extract_resume(team_b, "b.docx")
        for line in text.splitlines():
            self.assertIn(line.lstrip("• "), a)
            self.assertIn(line.lstrip("• "), b)
        self.assertIn("甲公司", a)
        self.assertIn("• 完成课程分析。", a)
        self.assertEqual(a.count("编写单元测试。"), 1)
        self.assertIn("乙公司", b)
        for line in ("甲公司", "开发实习生", "编写单元测试。", "岗位相关经历"):
            self.assertNotIn(line, b)
        styles = [p.style.name for p in Document(BytesIO(team_a)).paragraphs]
        self.assertEqual(styles.count("Heading 1"), 3)
        self.assertEqual(styles.count("List Bullet"), 2)

    def test_reject_incomplete_or_excessive_export(self):
        for args in (
            ("", "岗位", "", []), ("简历", " ", "", []),
            ("简历", "岗位", "", ["证据"] * 21), ("简历", "岗位", "", [None]),
            ("简历", "岗位", "", "不是列表"), ("x\n" * 1501, "岗位", "", []),
        ):
            with self.assertRaises(ValueError):
                make_docx(*args)


if __name__ == "__main__":
    unittest.main()
