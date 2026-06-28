# Prompt Document 2: Crawl Flow

The crawl flow should:
1. Accept a starting website URL and crawl depth.
2. Queue internal links and follow them while avoiding loops and duplicate work.
3. Download HTML, PDF, CSV, and text resources.
4. Extract relevant text and metadata.
5. Chunk content using RecursiveCharacterTextSplitter.
6. Generate embeddings and insert the resulting rows into BigQuery.
