"""
Classifier Service
-------------------
Consumes "document.uploaded" events, determines a coarse document class
(e.g. invoice / contract / report / other) from filename + content-type
heuristics (swap in a real model later), and publishes
"document.classified" for the Docling service to pick up.
"""
import json
import logging
import os

from kafka import KafkaConsumer, KafkaProducer

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("classifier")

KAFKA_BROKER = os.getenv("KAFKA_BROKER", "kafka:9092")
IN_TOPIC = "document.uploaded"
OUT_TOPIC = "document.classified"


def classify(filename: str, content_type: str | None) -> str:
    """Very small heuristic placeholder. Replace with a real classifier
    (e.g. a lightweight text/image model) as needed."""
    name = filename.lower()
    if "invoice" in name:
        return "invoice"
    if "contract" in name or "agreement" in name:
        return "contract"
    if content_type == "application/pdf":
        return "pdf_document"
    return "other"


def main():
    consumer = KafkaConsumer(
        IN_TOPIC,
        bootstrap_servers=KAFKA_BROKER,
        value_deserializer=lambda v: json.loads(v.decode("utf-8")),
        group_id="classifier-service",
        auto_offset_reset="earliest",
    )
    producer = KafkaProducer(
        bootstrap_servers=KAFKA_BROKER,
        value_serializer=lambda v: json.dumps(v).encode("utf-8"),
    )

    log.info("Classifier service listening on topic '%s'", IN_TOPIC)
    for message in consumer:
        event = message.value
        doc_class = classify(event.get("filename", ""), event.get("content_type"))
        event["doc_class"] = doc_class
        log.info("Classified %s as %s", event.get("document_id"), doc_class)
        producer.send(OUT_TOPIC, event)
        producer.flush()


if __name__ == "__main__":
    main()
