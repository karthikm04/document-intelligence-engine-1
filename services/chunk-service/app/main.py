"""
Chunk Service
-------------
Consumes "document.extracted" events, splits the extracted markdown
into overlapping chunks suitable for embedding, and publishes one
"chunk.created" event per chunk for the embedding service.
"""
import json
import logging
import os
import uuid

from kafka import KafkaConsumer, KafkaProducer

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("chunk-service")

KAFKA_BROKER = os.getenv("KAFKA_BROKER", "kafka:9092")
IN_TOPIC = "document.extracted"
OUT_TOPIC = "chunk.created"

CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "1000"))       # characters
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "150"))  # characters


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP):
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return chunks


def main():
    consumer = KafkaConsumer(
        IN_TOPIC,
        bootstrap_servers=KAFKA_BROKER,
        value_deserializer=lambda v: json.loads(v.decode("utf-8")),
        group_id="chunk-service",
        auto_offset_reset="earliest",
    )
    producer = KafkaProducer(
        bootstrap_servers=KAFKA_BROKER,
        value_serializer=lambda v: json.dumps(v).encode("utf-8"),
    )

    log.info("Chunk service listening on topic '%s'", IN_TOPIC)
    for message in consumer:
        event = message.value
        if event.get("extraction_status") != "success":
            log.info("Skipping %s (extraction failed)", event.get("document_id"))
            continue

        text = event.get("extracted_text", "")
        pieces = chunk_text(text)
        log.info("Split %s into %d chunks", event.get("document_id"), len(pieces))

        for idx, piece in enumerate(pieces):
            chunk_event = {
                "chunk_id": str(uuid.uuid4()),
                "document_id": event.get("document_id"),
                "doc_class": event.get("doc_class"),
                "chunk_index": idx,
                "text": piece,
            }
            producer.send(OUT_TOPIC, chunk_event)
        producer.flush()


if __name__ == "__main__":
    main()
