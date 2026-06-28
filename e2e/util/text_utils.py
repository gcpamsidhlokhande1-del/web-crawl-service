"""Utility helpers for text processing."""

import hashlib
import re
from typing import List


def clean_text(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def compute_checksum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_url(url: str) -> str:
    return url.strip()


def extract_headings(html_text: str) -> tuple[str, str]:
    headings = re.findall(r"<h([1-3])[^>]*>(.*?)</h\1>", html_text, flags=re.IGNORECASE | re.DOTALL)
    if not headings:
        return "", ""
    first_heading = re.sub(r"<.*?>", "", headings[0][1])
    second_heading = ""
    if len(headings) > 1:
        second_heading = re.sub(r"<.*?>", "", headings[1][1])
    return clean_text(first_heading), clean_text(second_heading)
