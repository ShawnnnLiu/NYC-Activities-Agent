import json
from dataclasses import asdict, dataclass, field


@dataclass
class StagedRecord:
    record_id: str
    source: str
    source_id: str
    kind: str
    title: str
    description: str
    category_hint: str
    tags: list
    location_text: str
    lat: float | None
    lon: float | None
    borough: str | None
    area_hint: str | None
    start: str | None
    end: str | None
    url: str | None
    source_url: str
    fetched_at: str
    details: dict = field(default_factory=dict)
    image_url: str | None = None
    embedding_text: str = ""
    embedding_sha256: str = ""


def write_records(records, path):
    with open(path, "w", encoding="utf-8") as handle:
        for record in records:
            line = json.dumps(asdict(record), ensure_ascii=False, sort_keys=True)
            handle.write(line + "\n")


def read_records(path):
    records = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.strip() == "":
                continue
            values = json.loads(line)
            records.append(StagedRecord(**values))
    return records


def assign_unique_ids(records):
    seen_counts = {}
    for record in records:
        base_id = record.record_id
        count = seen_counts.get(base_id, 0) + 1
        seen_counts[base_id] = count
        if count > 1:
            record.record_id = base_id + "-" + str(count)
            record.source_id = record.source_id + "-" + str(count)
    return records
