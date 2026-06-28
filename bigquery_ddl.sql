CREATE TABLE IF NOT EXISTS `your_project.your_dataset.web_crawl_data` (
    file_name STRING OPTIONS(description = "Parsed from the HTML page, PDF, CSV, image, or video source."),
    content_text STRING OPTIONS(description = "The text chunk from the file."),
    section_name STRING OPTIONS(description = "Derived from the website structure."),
    sub_section_name STRING OPTIONS(description = "Derived from the website structure."),
    website_url STRING OPTIONS(description = "The source URL."),
    check_sum STRING OPTIONS(description = "Used to avoid duplicate crawling."),
    chunk_size INT64 OPTIONS(description = "Size of the text chunk."),
    chunk_overlap INT64 OPTIONS(description = "Overlap between adjacent chunks."),
    insert_user STRING OPTIONS(description = "User who initiated the crawl."),
    insert_date TIMESTAMP OPTIONS(description = "Timestamp of insertion."),
    embedding ARRAY<FLOAT64> OPTIONS(description = "Vector embedding of content_text.")
);

CREATE OR REPLACE VECTOR INDEX idx_embeddings
ON `your_project.your_dataset.web_crawl_data`(embedding)
OPTIONS(distance_type = 'COSINE', index_type = 'TREE_AH');
