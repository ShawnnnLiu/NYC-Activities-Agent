import hashlib
import time

import numpy as np
from google import genai
from google.genai import errors, types

from planner.config import EMBED_DIMENSIONS, MODEL_EMBED

# Document and query formats for gemini-embedding-2 retrieval: https://ai.google.dev/gemini-api/docs/embeddings#task-types-embeddings-2
DOCUMENT_FORMAT = "title: {title} | text: {text}"
QUERY_FORMAT = "task: search result | query: {query}"

MAX_TEXTS_PER_REQUEST = 100
RETRY_STATUS_CODES = {429, 500, 503}
BATCH_RETRY_WAIT_SECONDS = [5, 15, 30, 60, 60]
LIVE_RETRY_WAIT_SECONDS = [1, 2]


def query_text(query):
    return QUERY_FORMAT.format(query=query)


def text_hash(text):
    key = MODEL_EMBED + "|" + str(EMBED_DIMENSIONS) + "|" + text
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def unit_length(vectors):
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vectors / norms


def request_embeddings(client, texts, retry_wait_seconds):
    contents = []
    for text in texts:
        contents.append(types.Content(parts=[types.Part(text=text)]))
    config = types.EmbedContentConfig(output_dimensionality=EMBED_DIMENSIONS)
    for wait_seconds in retry_wait_seconds + [None]:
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


def embed_texts(client, texts, retry_wait_seconds=BATCH_RETRY_WAIT_SECONDS):
    batches = []
    for start in range(0, len(texts), MAX_TEXTS_PER_REQUEST):
        batch = texts[start:start + MAX_TEXTS_PER_REQUEST]
        batches.append(request_embeddings(client, batch, retry_wait_seconds))
    if not batches:
        return np.zeros((0, EMBED_DIMENSIONS), dtype=np.float32)
    # gemini-embedding-001 returns unnormalized vectors below 3072 dimensions, so normalize for any model: https://ai.google.dev/gemini-api/docs/embeddings#quality-for-smaller-dimensions
    return unit_length(np.vstack(batches)).astype(np.float32)


def embed_queries(queries, client=None, retry_wait_seconds=LIVE_RETRY_WAIT_SECONDS):
    if client is None:
        client = genai.Client()
    texts = []
    for query in queries:
        texts.append(query_text(query))
    return embed_texts(client, texts, retry_wait_seconds)


def embed_documents(texts, client=None, retry_wait_seconds=LIVE_RETRY_WAIT_SECONDS):
    """Embed texts already in DOCUMENT_FORMAT."""
    if client is None:
        client = genai.Client()
    return embed_texts(client, list(texts), retry_wait_seconds)


def vector_to_blob(vector):
    return np.asarray(vector, dtype=np.float32).tobytes()


def blob_to_vector(blob):
    return np.frombuffer(blob, dtype=np.float32)
