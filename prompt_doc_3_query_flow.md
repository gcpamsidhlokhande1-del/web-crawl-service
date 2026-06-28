# Prompt Document 3: Query Flow

The query flow should:
1. Embed the user question using the same embedding model used during ingestion.
2. Run vector similarity search against BigQuery data.
3. Retrieve the most relevant chunks.
4. Build a Gemini prompt with these chunks as context.
5. Return the answer plus source references.
