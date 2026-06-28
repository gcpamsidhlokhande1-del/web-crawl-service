import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class BigQueryClientTests(unittest.TestCase):
    @patch("e2e.bigquery.big_query.TextEmbeddingModel.from_pretrained")
    @patch("e2e.bigquery.big_query.bigquery.Client")
    def test_uses_configured_project_when_initializing_client(self, mock_client, mock_embedding_model):
        os.environ["GCP_PROJECT"] = "project-40e5bf3f-dc00-4d50-aca"
        os.environ["BQ_DATASET"] = "my_dataset"
        mock_embedding_model.return_value = None
        mock_client.return_value.query.return_value.result.return_value = []

        from e2e.bigquery.big_query import BigQueryClient

        BigQueryClient()

        mock_client.assert_called_once_with(project="project-40e5bf3f-dc00-4d50-aca")


if __name__ == "__main__":
    unittest.main()
