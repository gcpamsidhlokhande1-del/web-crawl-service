import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class WebCrawlServiceTests(unittest.TestCase):
    @patch("e2e.service.web_crawl_service.BigQueryClient")
    def test_fetch_and_extract_uses_response_content_type_for_html(self, mock_bq_client):
        from e2e.service.web_crawl_service import WebCrawlService

        service = WebCrawlService()
        service.session.get = Mock(
            return_value=SimpleNamespace(
                status_code=200,
                headers={"content-type": "text/html; charset=utf-8"},
                content=b"<html><body><p>Hello from test</p></body></html>",
                text="<html><body><p>Hello from test</p></body></html>",
                raise_for_status=lambda: None,
            )
        )

        content_text, metadata = service._fetch_and_extract("https://example.com")

        self.assertIn("Hello from test", content_text)
        self.assertEqual(metadata["links"], [])

    @patch("e2e.service.web_crawl_service.BigQueryClient")
    def test_fetch_and_extract_sniffs_html_when_content_type_is_unknown(self, mock_bq_client):
        from e2e.service.web_crawl_service import WebCrawlService

        service = WebCrawlService()
        service.session.get = Mock(
            return_value=SimpleNamespace(
                status_code=200,
                headers={"content-type": "application/octet-stream"},
                content=b"<html><body><p>Hello from sniffed html</p></body></html>",
                text="<html><body><p>Hello from sniffed html</p></body></html>",
                raise_for_status=lambda: None,
            )
        )

        content_text, metadata = service._fetch_and_extract("https://example.com")

        self.assertIn("Hello from sniffed html", content_text)
        self.assertEqual(metadata["links"], [])


if __name__ == "__main__":
    unittest.main()
