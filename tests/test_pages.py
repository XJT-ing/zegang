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

    def test_pages_matching_worker_and_html(self):
        server={SITE:checked_html(),SITE+"sw.js":(PAGES/"sw.js").read_bytes()}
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
