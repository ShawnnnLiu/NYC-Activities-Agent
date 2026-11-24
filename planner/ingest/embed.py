import hashlib
import time

import numpy as np
from google import genai
from google.genai import errors, types

from planner.config import EMBED_DIMENSIONS, MODEL_EMBED
from planner.ingest.records import read_records

# Document and query formats for gemini-embedding-2 retrieval: https://ai.google.dev/gemini-api/docs/embeddings#task-types-embeddings-2
DOCUMENT_FORMAT = "title: {title} | text: {text}"
QUERY_FORMAT = "task: search result | query: {query}"

MAX_TEXTS_PER_REQUEST = 100
MAX_BODY_CHARACTERS = 6000
RETRY_STATUS_CODES = {429, 500, 503}
RETRY_WAIT_SECONDS = [5, 15, 30, 60, 60]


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


def query_text(query):
    return QUERY_FORMAT.format(query=query)


def text_hash(text):
    key = MODEL_EMBED + "|" + str(EMBED_DIMENSIONS) + "|" + text
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def unit_length(vectors):
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vectors / norms


def request_embeddings(client, texts):
    contents = []
    for text in texts:
        contents.append(types.Content(parts=[types.Part(text=text)]))
    config = types.EmbedContentConfig(output_dimensionality=EMBED_DIMENSIONS)
    for wait_seconds in RETRY_WAIT_SECONDS + [None]:
        try:
            response = client.models.embed_content(model=MODEL_EMBED, contents=contents, config=config)
            break
        except errors.APIError as error:
            if error.code not in RETRY_STATUS_CODES or wait_seconds is None:
                raise
            time.sleep(wait_seconds)
    rows = []
    for embedding in response.embeddings:
        rows.append(embedding.values)
    if len(rows) != len(texts):
        raise RuntimeError(f"Asked for {len(texts)} embeddings and received {len(rows)}")
    return np.array(rows, dtype=np.float32)


def embed_texts(client, texts):
    batches = []
    for start in range(0, len(texts), MAX_TEXTS_PER_REQUEST):
        batch = texts[start:start + MAX_TEXTS_PER_REQUEST]
        batches.append(request_embeddings(client, batch))
    if not batches:
        return np.zeros((0, EMBED_DIMENSIONS), dtype=np.float32)
    # gemini-embedding-001 returns unnormalized vectors below 3072 dimensions, so normalize for any model: https://ai.google.dev/gemini-api/docs/embeddings#quality-for-smaller-dimensions
    return unit_length(np.vstack(batches)).astype(np.float32)


def embed_queries(queries, client=None):
    if client is None:
        client = genai.Client()
    texts = []
    for query in queries:
        texts.append(query_text(query))
    return embed_texts(client, texts)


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
