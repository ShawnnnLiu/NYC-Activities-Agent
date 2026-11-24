import numpy as np

from planner.config import EMBED_DIMENSIONS
from planner import embeddings
from planner.ingest import embed
from planner.ingest.records import StagedRecord


class FakeEmbedding:
    def __init__(self, values):
        self.values = values


class FakeResponse:
    def __init__(self, embeddings):
        self.embeddings = embeddings


class FakeModels:
    def __init__(self):
        self.requested_texts = []

    def embed_content(self, model, contents, config):
        embeddings = []
        for content in contents:
            text = content.parts[0].text
            self.requested_texts.append(text)
            values = np.full(EMBED_DIMENSIONS, float(len(text)), dtype=np.float32)
            embeddings.append(FakeEmbedding(values.tolist()))
        return FakeResponse(embeddings)


class FakeClient:
    def __init__(self):
        self.models = FakeModels()


def make_record(title, description, category_hint="Museums", tags=None):
    return StagedRecord(
        record_id="test:" + title,
        source="test",
        source_id=title,
        kind="venue",
        title=title,
        description=description,
        category_hint=category_hint,
        tags=tags or [],
        location_text="",
        lat=None,
        lon=None,
        borough="manhattan",
        area_hint=None,
        start=None,
        end=None,
        url=None,
        source_url="https://example.org",
        fetched_at="2026-11-23T21:00:00-05:00",
    )


def test_document_text_uses_the_retrieval_format():
    record = make_record("Frick Collection", "Old master paintings.", tags=["Museums", "Art"])
    assert embed.document_text(record) == "title: Frick Collection | text: Museums. Art. Old master paintings."


def test_document_text_with_empty_body():
    record = make_record("Celebration", "", category_hint="")
    assert embed.document_text(record) == "title: Celebration | text: none"


def test_query_text():
    assert embeddings.query_text("jazz") == "task: search result | query: jazz"


def test_embed_records_reuses_vectors_and_embeds_each_new_text_once():
    kept = make_record("Kept", "Unchanged.")
    kept_hash = embeddings.text_hash(embed.document_text(kept))
    previous_vector = np.zeros(EMBED_DIMENSIONS, dtype=np.float32)
    previous_vector[0] = 1.0
    records = [kept, make_record("New", "Same text."), make_record("New", "Same text.")]
    client = FakeClient()
    matrix, stats = embed.embed_records(records, {kept_hash: previous_vector}, client)
    assert stats == {"new_texts_embedded": 1, "records_reused": 1}
    assert client.models.requested_texts == ["title: New | text: Museums. Same text."]
    assert matrix.shape == (3, EMBED_DIMENSIONS)
    assert np.array_equal(matrix[0], previous_vector)
    assert np.allclose(np.linalg.norm(matrix, axis=1), 1.0)
    assert records[1].embedding_sha256 == records[2].embedding_sha256
