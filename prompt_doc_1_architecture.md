# Prompt Document 1: Architecture Overview

This project implements a FastAPI-based service for crawling websites, extracting content from HTML, PDF, CSV, and text assets, chunking the content, generating embeddings, and storing the data in BigQuery for retrieval-augmented generation with Gemini.

Key design principles:
- Keep modules focused and loosely coupled.
- Use environment-driven configuration.
- Separate API, service, storage, model, config, and utility concerns.
- Support large-scale crawling through batched inserts and bounded link traversal.
