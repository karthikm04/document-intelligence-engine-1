# forms-service  (separate from the PDF -> DOCX / PPTX export)

Reads commercial invoices / customs forms by page geometry: each value is found by its position next to the printed
field name, and the item table by its header row. No carrier or form names in code - wording lives in app/fields.json
and in an override file you extend from the "Teach new wording" box of the web page (http://localhost:8003).

Downloads per form
  Replica DOCX   GET /forms/{id}/replica.docx   same page size, boxes, columns, fonts; all text editable (PDF only)
  Layout JSON    GET /forms/{id}/layout.json    every text block/line/span with position, font, size, colour; label/value pairs;
                                                tables and form grids; lines; images
  Data JSON      GET /forms/{id}/json?view=data extracted fields, parties, items, totals, checks
  Full JSON      GET /forms/{id}/json?view=full data + layout in one file
  Excel          GET /forms/{id}/xlsx           summary, items, checks

Checks (a failing check means status "review"; nothing is saved as correct)
  items add up to the printed subtotal / qty x unit value = line total / item weights add up to the printed net weight /
  quantities add up to total units / HS codes have 6-10 digits / tracking number present / exporter and consignee present /
  matches the uploaded shipping label (weight and recipient, looked up read-only in label-service's table by tracking number)

Not covered: CP72 postal declarations (label-service reads those), forms with no item-table header row,
photos for the DOCX replica (a photo has no text layer). Optional Claude fallback (app/llm.py) is untested end to end.
