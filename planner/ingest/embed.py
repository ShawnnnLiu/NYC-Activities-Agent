import numpy as np
from google import genai

from planner.config import EMBED_DIMENSIONS
from planner.embeddings import DOCUMENT_FORMAT, embed_texts, text_hash
from planner.ingest.records import read_records

MAX_BODY_CHARACTERS = 6000


def document_body(record):
    parts = []
    if record.category_hint:
        parts.append(record.category_hint)
    for tag in record.tags:
        if tag != record.category_hint:
            parts.append(tag)
    if record.description:
        parts.append(record.description)
    body = ". ".join(parts)
    if body == "":
        return "none"
    return body[:MAX_BODY_CHARACTERS]


def document_text(record):
    title = record.title or "none"
    return DOCUMENT_FORMAT.format(title=title, text=document_body(record))


def load_previous_vectors(records_path, vectors_path):
    if not records_path.exists() or not vectors_path.exists():
        return {}
    records = read_records(records_path)
    vectors = np.load(vectors_path)
    if len(records) != len(vectors) or vectors.shape[1] != EMBED_DIMENSIONS:
        return {}
    vectors_by_hash = {}
    for index, record in enumerate(records):
        if record.embedding_sha256:
            vectors_by_hash[record.embedding_sha256] = vectors[index]
    return vectors_by_hash


def embed_records(records, previous_vectors, client=None):
    vectors_by_hash = dict(previous_vectors)
    new_texts_by_hash = {}
    reused_count = 0
    for record in records:
        text = document_text(record)
        record.embedding_text = text
        record.embedding_sha256 = text_hash(text)
        if record.embedding_sha256 in vectors_by_hash:
            reused_count = reused_count + 1
        else:
            new_texts_by_hash[record.embedding_sha256] = text
    if new_texts_by_hash:
        if client is None:
            client = genai.Client()
        new_hashes = list(new_texts_by_hash)
        new_texts = []
        for new_hash in new_hashes:
            new_texts.append(new_texts_by_hash[new_hash])
        new_vectors = embed_texts(client, new_texts)
        for index, new_hash in enumerate(new_hashes):
            vectors_by_hash[new_hash] = new_vectors[index]
    matrix = np.zeros((len(records), EMBED_DIMENSIONS), dtype=np.float32)
    for index, record in enumerate(records):
        matrix[index] = vectors_by_hash[record.embedding_sha256]
    stats = {"new_texts_embedded": len(new_texts_by_hash), "records_reused": reused_count}
    return matrix, stats
