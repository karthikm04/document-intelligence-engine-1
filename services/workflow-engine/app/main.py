"""
Workflow Engine
----------------
Listens to every stage's Kafka topic and writes progress rows into
Postgres so the API Gateway (or any client) can query a document's
current status. This is the "source of truth" for pipeline state.
"""
import json
import logging
import os
import threading

import psycopg2
from kafka import KafkaConsumer

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("workflow-engine")

KAFKA_BROKER = os.getenv("KAFKA_BROKER", "kafka:9092")

PG_HOST = os.getenv("POSTGRES_HOST", "postgres")
PG_PORT = os.getenv("POSTGRES_PORT", "5432")
PG_DB = os.getenv("POSTGRES_DB", "docpipeline")
PG_USER = os.getenv("POSTGRES_USER", "docpipeline")
PG_PASSWORD = os.getenv("POSTGRES_PASSWORD", "docpipeline")

# topic -> stage name recorded in workflow_events
STAGES = {
    "document.uploaded": "uploaded",
    "document.classified": "classified",
    "document.extracted": "extracted",
    "chunk.created": "chunked",
}

# Explicit ordering so status can only move forward. Without this, the
# 4 independent consumer threads below race each other — whichever
# stage's message happens to get processed LAST wins, even if it's an
# earlier pipeline stage than one already recorded (e.g. a delayed
# "extracted" event overwriting a "chunked" status back to "extracted").
STAGE_ORDER = ["uploaded", "classified", "extracted", "chunked"]


def get_connection():
    return psycopg2.connect(
        host=PG_HOST, port=PG_PORT, dbname=PG_DB, user=PG_USER, password=PG_PASSWORD
    )


def record_event(conn, document_id: str, stage: str, status: str, detail: str = ""):
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO workflow_events (document_id, stage, status, detail)
            VALUES (%s, %s, %s, %s)
            """,
            (document_id, stage, status, detail),
        )
        # Only advance status forward — never let an out-of-order/late
        # event from an earlier stage overwrite a later one.
        cur.execute(
            """
            UPDATE documents
            SET status = %s, updated_at = now()
            WHERE id = %s
              AND array_position(%s::text[], status) < array_position(%s::text[], %s)
            """,
            (stage, document_id, STAGE_ORDER, STAGE_ORDER, stage),
        )
        conn.commit()


def consume_topic(topic: str, stage: str):
    consumer = KafkaConsumer(
        topic,
        bootstrap_servers=KAFKA_BROKER,
        value_deserializer=lambda v: json.loads(v.decode("utf-8")),
        group_id="workflow-engine",
        auto_offset_reset="earliest",
    )
    conn = get_connection()
    log.info("Watching topic '%s' -> stage '%s'", topic, stage)
    for message in consumer:
        event = message.value
        document_id = event.get("document_id")
        status = event.get("extraction_status", "ok")
        try:
            record_event(conn, document_id, stage, status)
            log.info("Recorded stage=%s doc=%s", stage, document_id)
        except Exception:  # noqa: BLE001
            log.exception("Failed to record event for doc %s", document_id)
            conn.rollback()


def main():
    threads = []
    for topic, stage in STAGES.items():
        t = threading.Thread(target=consume_topic, args=(topic, stage), daemon=True)
        t.start()
        threads.append(t)

    for t in threads:
        t.join()


if __name__ == "__main__":
    main()
