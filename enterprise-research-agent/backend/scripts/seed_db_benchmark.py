"""Create an isolated PostgreSQL fixture for ERA-61 DB loading benchmark.

WARNING:
    This script inserts synthetic data into the database configured by
    DATABASE_URL. Run it only against the local PostgreSQL database started
    by this repository's Docker Compose configuration. Never run it against
    production or a shared database.

Cleanup after benchmarking:
    The script prints the Collection ID and Owner ID. Keep these values.
    After all measurements are complete, remove the fixture using those exact
    IDs, deleting dependent rows in this order:

        DELETE FROM chunks
        WHERE document_id IN (
            SELECT id FROM documents
            WHERE collection_id = '<COLLECTION_ID>'::uuid
              AND owner_id = '<OWNER_ID>'::uuid
        );

        DELETE FROM documents
        WHERE collection_id = '<COLLECTION_ID>'::uuid
          AND owner_id = '<OWNER_ID>'::uuid;

        DELETE FROM collections
        WHERE id = '<COLLECTION_ID>'::uuid
          AND owner_id = '<OWNER_ID>'::uuid;

    Execute the statements in one transaction against the same local
    Docker Compose database. Replace both placeholders with the IDs printed
    by this script. Do not delete fixtures by collection name alone.
"""

from __future__ import annotations

import argparse
import hashlib
import uuid

from sqlalchemy import insert, select

from app.db.session import get_sessionmaker
from app.models.collection import Collection
from app.models.document import EMBEDDING_DIM, Chunk, Document, DocumentStatus
from app.models.user import User

COLLECTION_NAME = "ERA-61 DB Loading Benchmark"
FILENAME = "era-61-db-loading-fixture.txt"


def build_chunk(ordinal: int, document_id: uuid.UUID) -> dict:
    prefix = f"ERA-61 synthetic benchmark chunk {ordinal:06d}. Section {(ordinal // 100) + 1}. "
    body = (
        "Synthetic security reference content for measuring authorized "
        "PostgreSQL chunk loading. This fixture is not intended for semantic "
        "retrieval quality evaluation. "
    )
    text = (prefix + body * 20)[:1000].ljust(1000)

    return {
        "id": uuid.uuid4(),
        "document_id": document_id,
        "ordinal": ordinal,
        "text": text,
        "page": ordinal // 20 + 1,
        "section": f"Synthetic section {(ordinal // 100) + 1}",
        "embedding": [0.0] * EMBEDDING_DIM,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create an isolated ERA-61 PostgreSQL benchmark fixture."
    )
    parser.add_argument("--owner-id", required=True, type=uuid.UUID)
    parser.add_argument("--chunks", type=int, default=30000)
    parser.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args()

    if args.chunks <= 0 or args.batch_size <= 0:
        parser.error("chunks and batch-size must be positive.")

    collection_id = uuid.uuid4()
    document_id = uuid.uuid4()
    sha256 = hashlib.sha256(f"era-61-db-benchmark-{collection_id}".encode()).hexdigest()

    with get_sessionmaker()() as db, db.begin():
        user_exists = db.execute(
            select(User.id).where(User.id == args.owner_id)
        ).scalar_one_or_none()

        if user_exists is None:
            raise ValueError(f"Owner does not exist: {args.owner_id}")

        existing = db.execute(
            select(Collection.id).where(
                Collection.owner_id == args.owner_id,
                Collection.name == COLLECTION_NAME,
            )
        ).scalar_one_or_none()

        if existing is not None:
            raise ValueError(
                f"Benchmark collection already exists: {existing}. "
                "Use a different collection name or clean up the old fixture."
            )

        collection = Collection(
            id=collection_id,
            owner_id=args.owner_id,
            name=COLLECTION_NAME,
            description="Synthetic fixture for ERA-61 PostgreSQL loading benchmark.",
        )
        db.add(collection)
        db.flush()

        document = Document(
            id=document_id,
            owner_id=args.owner_id,
            collection_id=collection_id,
            filename=FILENAME,
            content_type="text/plain",
            size_bytes=0,
            sha256=sha256,
            storage_path=f"benchmark://era-61/{document_id}",
            status=DocumentStatus.READY,
            attempts=0,
        )
        db.add(document)
        db.flush()

        for start in range(0, args.chunks, args.batch_size):
            stop = min(start + args.batch_size, args.chunks)
            rows = [build_chunk(ordinal, document_id) for ordinal in range(start, stop)]
            db.execute(insert(Chunk), rows)
            print(f"Inserted {stop:,}/{args.chunks:,} chunks")

    print("\nFixture created successfully.")
    print(f"Collection ID: {collection_id}")
    print(f"Owner ID:      {args.owner_id}")
    print(f"Document ID:   {document_id}")
    print(f"Chunk count:   {args.chunks:,}")


if __name__ == "__main__":
    main()
