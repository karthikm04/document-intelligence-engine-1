"""
Embedding Service
------------------
Consumes "chunk.created" events, embeds the chunk text with a local
sentence-transformers model, and upserts the vector into Qdrant so it
becomes searchable.
"""
import json
import logging
import os

from kafka import KafkaConsumer
from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("embedding-service")

KAFKA_BROKER = os.getenv("KAFKA_BROKER", "kafka:9092")
IN_TOPIC = "chunk.created"

QDRANT_HOST = os.getenv("QDRANT_HOST", "qdrant")
QDRANT_PORT = int(os.getenv("QDRANT_PORT", "6333"))
COLLECTION_NAME = os.getenv("QDRANT_COLLECTION", "document_chunks")

EMBEDDING_MODEL_NAME = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
EMBEDDING_DIM = 384  # matches all-MiniLM-L6-v2

_model = None


def get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer

        _model = SentenceTransformer(EMBEDDING_MODEL_NAME)
    return _model


def ensure_collection(client: QdrantClient):
    existing = [c.name for c in client.get_collections().collections]
    if COLLECTION_NAME not in existing:
        client.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=qmodels.VectorParams(size=EMBEDDING_DIM, distance=qmodels.Distance.COSINE),
        )
        log.info("Created Qdrant collection '%s'", COLLECTION_NAME)


def main():
    client = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)
    ensure_collection(client)
    model = get_model()

    consumer = KafkaConsumer(
        IN_TOPIC,
        bootstrap_servers=KAFKA_BROKER,
        value_deserializer=lambda v: json.loads(v.decode("utf-8")),
        group_id="embedding-service",
        auto_offset_reset="earliest",
    )

    log.info("Embedding service listening on topic '%s'", IN_TOPIC)
    for message in consumer:
        chunk = message.value
        text = chunk.get("text", "")
        if not text.strip():
            continue

        vector = model.encode(text).tolist()

        client.upsert(
            collection_name=COLLECTION_NAME,
            points=[
                qmodels.PointStruct(
                    id=chunk["chunk_id"],
                    vector=vector,
                    payload={
                        "document_id": chunk.get("document_id"),
                        "doc_class": chunk.get("doc_class"),
                        "chunk_index": chunk.get("chunk_index"),
                        "text": text,
                    },
                )
            ],
        )
        log.info("Upserted embedding for chunk %s (doc %s)", chunk.get("chunk_id"), chunk.get("document_id"))


if __name__ == "__main__":
    main()
