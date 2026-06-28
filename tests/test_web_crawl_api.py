import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class WebCrawlApiPersistenceTests(unittest.TestCase):
    def test_persisted_job_store_recovers_after_reload(self):
        from e2e.api import web_crawl

        with tempfile.TemporaryDirectory() as tmp_dir:
            store_path = Path(tmp_dir) / "crawl_jobs.json"
            web_crawl._JOB_STORE_PATH = store_path
            web_crawl._job_store = {}

            web_crawl._job_store["job-123"] = {
                "job_id": "job-123",
                "status": "pending",
                "message": "queued",
                "website_url": "https://example.com",
                "created_at": "2026-06-28T00:00:00+00:00",
                "started_at": None,
                "completed_at": None,
                "inserted_rows": None,
                "total_pages_crawled": None,
                "total_chunks_created": None,
                "error_details": None,
                "request_id": "req-123",
                "payload": {},
            }
            web_crawl._persist_job_store()

            web_crawl._job_store = {}
            web_crawl._load_job_store_from_disk()

            self.assertIn("job-123", web_crawl._job_store)
            self.assertEqual(web_crawl._job_store["job-123"]["status"], "pending")


if __name__ == "__main__":
    unittest.main()
