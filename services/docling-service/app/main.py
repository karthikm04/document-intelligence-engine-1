"""
Docling Service
----------------
Replaces Tika + pdfplumber + Tesseract OCR with a single extraction
pipeline powered by Docling. Consumes "document.classified" events,
loads the raw file from the shared upload volume, converts it to
structured text/markdown (with OCR handled internally by Docling when
needed), and publishes "document.extracted" for the chunk service.

DOCX/PPTX are NOT built here. Both are built on-demand in
export-service directly from the original PDF via PyMuPDF, which
preserves the PDF's page-by-page visual layout -- Docling's structured
output is good for search text, but it restructures/reflows content
rather than replicating the original layout, so it's the wrong source
for "make the export look like the PDF." Building it here too would
just be duplicate work slowing extraction down for a file nothing
serves.

Note: Docling downloads model weights on first run and is CPU/RAM
hungry (~5GB budgeted). See requirements.txt for the pinned version.
"""
import json
import logging
import os

from kafka import KafkaConsumer, KafkaProducer

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("docling-service")

KAFKA_BROKER = os.getenv("KAFKA_BROKER", "kafka:9092")
IN_TOPIC = "document.classified"
OUT_TOPIC = "document.extracted"
UPLOAD_DIR = "/data/uploads"
EXTRACTED_DIR = "/data/extracted"

_converter = None


def get_converter():
    """Lazily import/construct the Docling converter so the service can
    boot (and pass health checks) even before the model weights are
    warmed up."""
    global _converter
    if _converter is None:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption

        # RapidOCR runs on ONNXRuntime (CPU-friendly, no PaddlePaddle
        # needed) and is lighter/faster than EasyOCR, which keeps this
        # service inside its 5GB RAM budget.
        pipeline_options = PdfPipelineOptions()
        pipeline_options.do_ocr = True
        pipeline_options.ocr_options = RapidOcrOptions()

        # Page/picture image rendering is OFF: nothing downstream reads
        # these (export-service builds DOCX/PPTX independently straight
        # from the original PDF, not from these renders). Generating
        # full-resolution images for every page was pure wasted work --
        # this was one of the two biggest chunks of the 5-8 min
        # extraction time on large PDFs, along with the retry-loop bug
        # (fixed below in main()).
        pipeline_options.generate_page_images = False
        pipeline_options.generate_picture_images = False

        # Table structure recognition: still on. This is what makes the
        # extracted markdown (used for search chunking) correctly
        # represent tables instead of garbling them into a wall of
        # numbers -- it costs real time but affects search quality, not
        # export quality. If search doesn't need to find things inside
        # tables specifically, set this to False for a further speed
        # win; leaving it True as the safer default.
        pipeline_options.do_table_structure = True

        _converter = DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)
            }
        )
    return _converter


def extract_document(document_id: str):
    """Runs Docling on the uploaded file and persists the structured
    markdown to the shared /data/extracted volume (used for search
    chunking downstream). No DOCX/images are built here -- see module
    docstring."""
    path = os.path.join(UPLOAD_DIR, document_id)
    if not os.path.exists(path):
        raise FileNotFoundError(f"No uploaded file found for {document_id} at {path}")

    converter = get_converter()
    result = converter.convert(path)
    doc = result.document

    out_dir = os.path.join(EXTRACTED_DIR, document_id)
    os.makedirs(out_dir, exist_ok=True)

    markdown_text = doc.export_to_markdown()
    with open(os.path.join(out_dir, "content.md"), "w", encoding="utf-8") as f:
        f.write(markdown_text)

    # FIX: page_count used to come from counting saved page images,
    # which silently became 0 once image generation was turned off
    # above. len(doc.pages) is Docling's own page count and doesn't
    # depend on image rendering at all.
    page_count = len(doc.pages)

    return markdown_text, page_count


def main():
    consumer = KafkaConsumer(
        IN_TOPIC,
        bootstrap_servers=KAFKA_BROKER,
        value_deserializer=lambda v: json.loads(v.decode("utf-8")),
        group_id="docling-service",
        auto_offset_reset="earliest",
        enable_auto_commit=False,
        # Docling extraction on a large/scanned PDF can take several
        # minutes and this loop blocks the whole time -- no poll() call
        # happens until it's done, so the default 5-minute
        # max_poll_interval_ms was shorter than real extraction time.
        # Kafka then assumed the consumer was dead, rebalanced the
        # partition away mid-processing, and the uncommitted offset
        # caused the SAME document to be redelivered and reprocessed
        # from scratch -- repeatedly, forever, blocking every document
        # queued behind it. 30 minutes gives real headroom; commits are
        # now explicit (below), which is what actually stops the loop.
        max_poll_interval_ms=30 * 60 * 1000,
        session_timeout_ms=45_000,
        max_poll_records=1,
    )
    producer = KafkaProducer(
        bootstrap_servers=KAFKA_BROKER,
        value_serializer=lambda v: json.dumps(v).encode("utf-8"),
    )

    log.info("Docling service listening on topic '%s'", IN_TOPIC)
    for message in consumer:
        event = message.value
        document_id = event.get("document_id")
        try:
            text, page_count = extract_document(document_id)
            event["extracted_text"] = text
            event["extraction_status"] = "success"
            event["page_count"] = page_count
            log.info("Extracted %d chars / %d pages for %s", len(text), page_count, document_id)
        except Exception as exc:  # noqa: BLE001
            log.exception("Extraction failed for %s", document_id)
            event["extraction_status"] = "error"
            event["extraction_error"] = str(exc)

        producer.send(OUT_TOPIC, event)
        producer.flush()

        # Commit only now that the document is fully processed and
        # published. With auto-commit off, this is the only place the
        # offset advances -- a crash mid-extraction redelivers that one
        # document instead of either looping forever (old bug) or
        # silently skipping it.
        consumer.commit()


if __name__ == "__main__":
    main()