import argparse
import gzip
import json
from pathlib import Path

import numpy as np

from planner import config
from planner.embeddings import DOCUMENT_FORMAT
from planner.ingest import curated, nyc_parks, nyc_permitted_events, wikivoyage
from planner.ingest.embed import embed_records, load_previous_vectors
from planner.ingest.records import write_records

SOURCES = {
    curated.SOURCE: curated,
    wikivoyage.SOURCE: wikivoyage,
    nyc_parks.SOURCE: nyc_parks,
    nyc_permitted_events.SOURCE: nyc_permitted_events,
}


def relative_to_repo(path):
    return str(Path(path).resolve().relative_to(config.REPO_ROOT))


def save_snapshot(source_name, payload, fetched_at):
    directory = config.SNAPSHOT_DIR / source_name
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (fetched_at[:10] + ".json.gz")
    snapshot = {"source": source_name, "fetched_at": fetched_at, "payload": payload}
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump(snapshot, handle, ensure_ascii=False)
    return path


def load_snapshot(path):
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def fetch_snapshot(source_name):
    module = SOURCES[source_name]
    payload = module.fetch()
    fetched_at = config.now().isoformat(timespec="seconds")
    path = save_snapshot(source_name, payload, fetched_at)
    return {"source": source_name, "fetched_at": fetched_at, "payload": payload}, path


def write_staging(source_name, records, vectors, manifest):
    directory = config.STAGING_DIR / source_name
    directory.mkdir(parents=True, exist_ok=True)
    write_records(records, directory / "records.jsonl")
    np.save(directory / "embeddings.npy", vectors)
    with open(directory / "manifest.json", "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return directory


def run_source(source_name, snapshot_path=None):
    if snapshot_path is None:
        snapshot, snapshot_path = fetch_snapshot(source_name)
    else:
        snapshot = load_snapshot(snapshot_path)
        if snapshot["source"] != source_name:
            raise ValueError(f"{snapshot_path} holds {snapshot['source']}, not {source_name}")
    module = SOURCES[source_name]
    records = module.extract(snapshot["payload"], snapshot["fetched_at"])
    staging_directory = config.STAGING_DIR / source_name
    previous_vectors = load_previous_vectors(
        staging_directory / "records.jsonl",
        staging_directory / "embeddings.npy",
    )
    vectors, stats = embed_records(records, previous_vectors)
    manifest = {
        "source": source_name,
        "snapshot": relative_to_repo(snapshot_path),
        "fetched_at": snapshot["fetched_at"],
        "record_count": len(records),
        "embedding_model": config.MODEL_EMBED,
        "embedding_dimensions": config.EMBED_DIMENSIONS,
        "embedding_document_format": DOCUMENT_FORMAT,
        "embeddings_unit_length": True,
        "new_texts_embedded": stats["new_texts_embedded"],
        "records_reused": stats["records_reused"],
        "built_at": config.now().isoformat(timespec="seconds"),
    }
    directory = write_staging(source_name, records, vectors, manifest)
    print(
        f"{source_name}: {len(records)} records, "
        f"{stats['new_texts_embedded']} new embeddings, "
        f"{stats['records_reused']} reused, written to {relative_to_repo(directory)}"
    )


def parse_arguments():
    parser = argparse.ArgumentParser(description="Fetch a source, stage its records, and embed them.")
    choices = sorted(SOURCES) + ["all"]
    parser.add_argument("--source", required=True, choices=choices)
    parser.add_argument("--snapshot", type=Path, help="Rebuild from a saved snapshot instead of fetching")
    arguments = parser.parse_args()
    if arguments.snapshot is not None and arguments.source == "all":
        parser.error("--snapshot needs a single --source")
    return arguments


def main():
    arguments = parse_arguments()
    if arguments.source == "all":
        for source_name in sorted(SOURCES):
            run_source(source_name)
    else:
        run_source(arguments.source, arguments.snapshot)


if __name__ == "__main__":
    main()
