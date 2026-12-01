import numpy as np

from planner import config
from planner.embeddings import blob_to_vector, query_text, text_hash, vector_to_blob


def cached_vectors(connection, hashes):
    vectors = {}
    for text_sha256 in hashes:
        row = connection.execute(
            "SELECT vector FROM embedding_cache WHERE text_sha256 = ?",
            (text_sha256,),
        ).fetchone()
        if row is not None:
            vectors[text_sha256] = blob_to_vector(row["vector"])
    return vectors


def store_vectors(connection, vectors_by_hash):
    created_at = config.now().isoformat(timespec="seconds")
    with connection:
        for text_sha256, vector in vectors_by_hash.items():
            connection.execute(
                "INSERT OR REPLACE INTO embedding_cache (text_sha256, model, dimensions, vector, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (text_sha256, config.MODEL_EMBED, config.EMBED_DIMENSIONS, vector_to_blob(vector), created_at),
            )


def query_vectors(connection, queries, embed_queries):
    hashes = []
    for query in queries:
        hashes.append(text_hash(query_text(query)))
    vectors = cached_vectors(connection, hashes)
    missing_queries = []
    missing_hashes = []
    for query, text_sha256 in zip(queries, hashes, strict=True):
        if text_sha256 not in vectors and text_sha256 not in missing_hashes:
            missing_queries.append(query)
            missing_hashes.append(text_sha256)
    if missing_queries:
        new_vectors = embed_queries(missing_queries)
        new_by_hash = {}
        for index, text_sha256 in enumerate(missing_hashes):
            new_by_hash[text_sha256] = new_vectors[index]
        store_vectors(connection, new_by_hash)
        vectors.update(new_by_hash)
    matrix = np.zeros((len(queries), config.EMBED_DIMENSIONS), dtype=np.float32)
    for index, text_sha256 in enumerate(hashes):
        matrix[index] = vectors[text_sha256]
    return matrix


def document_vectors(connection, texts, embed_documents):
    """Vectors for formatted document texts, from the cache or one embedding call for the rest."""
    hashes = []
    for text in texts:
        hashes.append(text_hash(text))
    vectors = cached_vectors(connection, hashes)
    missing_texts = []
    missing_hashes = []
    for text, text_sha256 in zip(texts, hashes, strict=True):
        if text_sha256 not in vectors and text_sha256 not in missing_hashes:
            missing_texts.append(text)
            missing_hashes.append(text_sha256)
    if missing_texts:
        new_vectors = embed_documents(missing_texts)
        new_by_hash = {}
        for index, text_sha256 in enumerate(missing_hashes):
            new_by_hash[text_sha256] = new_vectors[index]
        store_vectors(connection, new_by_hash)
        vectors.update(new_by_hash)
    rows = []
    for text_sha256 in hashes:
        rows.append(vectors[text_sha256])
    return rows
