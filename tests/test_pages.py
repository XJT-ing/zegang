"""Deployment checks runnable on a public clone using only Python's standard library."""
import unittest

from tools.build_portable import embedded_feed, render
from tools.check_deployment import checked_html, PAGES, SITE, verify_pages


class PagesTest(unittest.TestCase):
    def test_rebuild_from_public_inputs(self):
        feed = embedded_feed()
        self.assertEqual(render(feed)[1], checked_html())
        self.assertEqual(len(feed["model"]["rows"]), len(feed["jobs"]))
        self.assertEqual(set(feed["model"]["fields"]), {"exp_title","exp_body96"})
        self.assertTrue(all(j["url"].startswith("https://") and not {"body","phone","email","resume"}&j.keys()
                            for j in feed["jobs"]))

    def test_no_unexpected_pages_files(self):
        self.assertEqual({p.name for p in PAGES.iterdir()},
                         {"index.html",".nojekyll","sw.js","study.html","qr.png"})
        self.assertTrue((PAGES/"qr.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
        text=checked_html().decode()
        for s in ("connect-src 'none'","worker-src 'self'","navigator.serviceWorker.register"):
            self.assertIn(s,text)
        for s in ("file://","/api/","http://127.0.0.1","<script src="):
            self.assertNotIn(s,text)

    def test_offline_reader_is_pinned_and_self_contained(self):
        from base64 import b64encode
        from gzip import decompress
        reader = (PAGES.parent / "vendor" / "pdfjs" / "reader.js.gz").read_bytes()
        page = checked_html()
        self.assertEqual(page.count(b64encode(reader)), 1)
        self.assertNotIn(b"__ZEGANG_PDFJS_GZIP__", page)
        self.assertIn(b"worker-src 'self' blob:", page)
        self.assertNotIn(b"'unsafe-eval'", page)
        self.assertNotIn(b"'unsafe-inline'", page)
        self.assertIn(b"Adobe-GB1-UCS2.bcmap", decompress(reader))
        for mime in (b"application/pdf", b"application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"text/plain"):
            self.assertIn(mime, page)

    def test_pages_matching_worker_and_html(self):
        server={SITE:checked_html(),SITE+"sw.js":(PAGES/"sw.js").read_bytes(),
                SITE+"study.html":(PAGES/"study.html").read_bytes()}
        def fetch(url,limit):
            return server[url][:limit+1]
        self.assertEqual(verify_pages(SITE,fetch),SITE)
        for url in ("https://github.com/XJT-ing/zegang","https://other.github.io/zegang/","http://xjt-ing.github.io/zegang/"):
            with self.assertRaises(ValueError):
                verify_pages(url,fetch)
        for url in server:
            valid=server[url]
            server[url]=b"other build"
            with self.assertRaises(ValueError):
                verify_pages(SITE,fetch)
            server[url]=valid
