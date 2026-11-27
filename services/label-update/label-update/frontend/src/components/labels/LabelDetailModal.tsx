import { Fragment, useEffect, useMemo, useState, type ReactNode } from "react";
import { AlertTriangle, Check, Copy, Download, ExternalLink, Loader2, Trash2, X } from "lucide-react";
import { deleteLabel, getLabelFileUrl } from "../../lib/api";
import { LABEL_SERVICE_URL } from "../../lib/config";
import { ApiError, type Label } from "../../lib/types";
import { carrierBadgeClass } from "./carrier";

/*
 * One label, one document.
 * Everything in this window comes from a single request:
 *   GET /labels/{id}/json   (label-service, clean per-label JSON)
 * so the Summary, the JSON tab and the downloaded file always agree.
 */

type Json = string | number | boolean | null | Json[] | { [k: string]: Json };
type Obj = { [k: string]: Json };

interface LabelDoc {
  label_id: string;
  source?: { filename?: string; file_type?: string; pages?: number[]; text_read_by?: string; uploaded_at?: string };
  carrier?: { name?: string; confidence?: number; detected_from?: string };
  shipment?: Obj;
  sender?: Obj;
  recipient?: Obj;
  package?: Obj;
  references?: Record<string, string>;
  customs?: Obj;
  routing?: Obj;
  barcodes?: { value: string; format?: string; type?: string; note?: string }[];
  other_fields?: { label: string; value: string }[];
  other_text?: string[];
  quality?: {
    status?: "ok" | "review" | "conflict";
    confidence?: number;
    ocr_confidence?: number;
    conflicts?: string[];
    warnings?: string[];
  };
  raw_text?: string;
}

interface LabelDetailModalProps {
  label: Label;
  onClose: () => void;
  onDeleted: () => void;
}

type Tab = "summary" | "json" | "text";
type Row = readonly [string, string];

const TABS: { id: Tab; name: string }[] = [
  { id: "summary", name: "Summary" },
  { id: "json", name: "JSON" },
  { id: "text", name: "Source text" },
];

const STATUS_STYLE: Record<string, string> = {
  ok: "bg-emerald-50 text-emerald-800 dark:bg-emerald-950/30 dark:text-emerald-300",
  review: "bg-amber-50 text-amber-800 dark:bg-amber-950/30 dark:text-amber-300",
  conflict: "bg-red-50 text-red-700 dark:bg-red-950/30 dark:text-red-400",
};
const STATUS_TEXT: Record<string, string> = {
  ok: "Values look consistent",
  review: "Please check this label",
  conflict: "Values disagree",
};

const focusRing =
  "outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-1 dark:focus-visible:ring-offset-slate-900";

/** Turns a stored value (string, {value, unit}, dimensions, lists...) into display text. */
function show(v: Json | undefined): string {
  if (v === null || v === undefined) return "";
  if (Array.isArray(v)) return v.map(show).filter(Boolean).join(", ");
  if (typeof v === "object") {
    const o = v as { [k: string]: Json };
    if ("length" in o && "width" in o && "height" in o) {
      return `${o.length} × ${o.width} × ${o.height}${o.unit ? " " + o.unit : ""}`;
    }
    if ("value" in o) return `${o.value}${o.unit ? " " + o.unit : o.currency ? " " + o.currency : ""}`;
    if ("index" in o && "total" in o) return `${o.index} of ${o.total}`;
    return Object.entries(o)
      .map(([, x]) => show(x))
      .filter(Boolean)
      .join(", ");
  }
  if (typeof v === "boolean") return v ? "yes" : "no";
  return String(v);
}

const sentence = (k: string) => {
  const s = k.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
};

/** Object -> label/value rows. Unknown keys still show, so new backend fields appear automatically. */
function toRows(data: Obj | undefined, labels: Record<string, string> = {}, first: string[] = []): Row[] {
  const rank = (k: string) => (first.includes(k) ? first.indexOf(k) : first.length);
  return Object.entries(data ?? {})
    .sort(([a], [b]) => rank(a) - rank(b))
    .map(([k, v]) => [labels[k] ?? sentence(k), show(v)] as const)
    .filter(([, v]) => v !== "");
}

function Spec({ title, rows }: { title: string; rows: Row[] }) {
  if (!rows.length) return null;
  return (
    <section>
      <h4 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">{title}</h4>
      <dl className="grid grid-cols-[8.5rem_1fr] gap-x-4 gap-y-1.5 text-sm">
        {rows.map(([k, v], i) => (
          <Fragment key={`${k}-${i}`}>
            <dt className="text-slate-500 dark:text-slate-400">{k}</dt>
            <dd className="min-w-0 break-words text-slate-800 dark:text-slate-100">{v}</dd>
          </Fragment>
        ))}
      </dl>
    </section>
  );
}

const PARTY_KNOWN = [
  "name", "company", "department", "address_line_1", "address_line_2", "address",
  "city", "state", "postal_code", "country", "full_address", "phone", "email",
];

/** A sender / recipient as a readable address block. */
function Party({ title, p }: { title: string; p?: Obj }) {
  const heading = (
    <h4 className="mb-1.5 text-sm font-semibold text-slate-700 dark:text-slate-200">{title}</h4>
  );
  if (!p || !Object.keys(p).length) {
    return (
      <section>
        {heading}
        <p className="text-sm text-slate-400">Not found on this label.</p>
      </section>
    );
  }
  const s = (k: string) => {
    const v = p[k];
    return typeof v === "string" || typeof v === "number" ? String(v) : "";
  };
  const headline = s("name") || s("company") || s("department");
  const cityLine = [s("city"), [s("state"), s("postal_code")].filter(Boolean).join(" ")].filter(Boolean).join(", ");
  const lines = [
    s("name") ? s("company") : "",
    s("department") !== headline ? s("department") : "",
    s("address_line_1") || s("address"),
    s("address_line_2"),
    cityLine,
    s("country"),
  ].filter(Boolean);
  const contact = [s("phone"), s("email")].filter(Boolean);
  const extra = toRows(
    Object.fromEntries(Object.entries(p).filter(([k]) => !PARTY_KNOWN.includes(k))) as Obj
  );
  return (
    <section>
      {heading}
      <address className="text-sm not-italic leading-relaxed text-slate-700 dark:text-slate-200">
        {headline && <p className="font-medium text-slate-900 dark:text-slate-50">{headline}</p>}
        {lines.map((ln, i) => (
          <p key={`${ln}-${i}`}>{ln}</p>
        ))}
        {contact.map((c) => (
          <p key={c} className="text-slate-500 dark:text-slate-400">{c}</p>
        ))}
        {extra.map(([k, v]) => (
          <p key={k} className="text-slate-500 dark:text-slate-400">{k}: {v}</p>
        ))}
      </address>
    </section>
  );
}

/** Pretty JSON with the keys tinted so the structure is easy to scan. */
function JsonView({ text }: { text: string }) {
  return (
    <pre className="overflow-x-auto rounded-lg bg-slate-50 p-3 font-mono text-xs leading-relaxed text-slate-700 dark:bg-slate-800 dark:text-slate-200">
      {text.split("\n").map((line, i) => {
        const m = line.match(/^(\s*)("(?:[^"\\]|\\.)*")(:\s?)(.*)$/);
        return (
          <div key={i} className="whitespace-pre">
            {m ? (
              <>
                {m[1]}
                <span className="text-sky-700 dark:text-sky-300">{m[2]}</span>
                {m[3]}
                {m[4]}
              </>
            ) : (
              line || " "
            )}
          </div>
        );
      })}
    </pre>
  );
}

function primaryLinkClass(enabled: boolean) {
  return `flex items-center gap-1.5 rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700 ${focusRing} ${
    enabled ? "" : "pointer-events-none opacity-50"
  }`;
}

export function LabelDetailModal({ label, onClose, onDeleted }: LabelDetailModalProps) {
  const [doc, setDoc] = useState<LabelDoc | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("summary");
  const [includeText, setIncludeText] = useState(false);
  const [copied, setCopied] = useState(false);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [onClose]);

  // One request per label: its own clean JSON document (with the source text included).
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch(`${LABEL_SERVICE_URL}/labels/${label.id}/json?include_text=1`);
        if (!res.ok) {
          const body = (await res.json().catch(() => null)) as { detail?: string } | null;
          if (res.status === 404 && body?.detail === "label not found") {
            throw new ApiError("This label no longer exists.", 404);
          }
          if (res.status === 404) {
            throw new ApiError(
              "The label service is missing the JSON export. Replace services/label-service/app/main.py with the latest version, then run: docker compose up -d --build label-service",
              404
            );
          }
          throw new ApiError(`Could not load this label (HTTP ${res.status}).`, res.status);
        }
        const data = (await res.json()) as LabelDoc;
        if (!cancelled) setDoc(data);
      } catch (err) {
        if (cancelled) return;
        setError(
          err instanceof ApiError ? err.message : `Could not reach the label service at ${LABEL_SERVICE_URL}.`
        );
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [label.id]);

  // The JSON shown (and copied) is exactly what the download contains.
  const jsonText = useMemo(() => {
    if (!doc) return "";
    const { raw_text, ...withoutText } = doc;
    return JSON.stringify(includeText ? { ...withoutText, raw_text } : withoutText, null, 2);
  }, [doc, includeText]);

  const downloadHref = `${LABEL_SERVICE_URL}/labels/${label.id}/json?download=1${includeText ? "&include_text=1" : ""}`;

  const copyJson = async () => {
    try {
      await navigator.clipboard.writeText(jsonText);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setError("The browser blocked copying. Use Download JSON instead.");
    }
  };

  const handleDelete = async () => {
    if (!window.confirm("Delete this label record?")) return;
    setDeleting(true);
    try {
      await deleteLabel(label.id);
      onDeleted();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Delete failed.");
      setDeleting(false);
    }
  };

  // ---- header values (fall back to the list row until the document arrives)
  const carrierName = doc?.carrier?.name ?? label.carrier ?? "Unknown";
  const trackingRaw = doc?.shipment?.tracking_number;
  const tracking = typeof trackingRaw === "string" ? trackingRaw : label.tracking_number;
  const pages = doc?.source?.pages ?? [];
  const pageNote = pages.length > 1 ? `pages ${pages.join(", ")} merged` : label.page && label.page > 1 ? `page ${label.page}` : "";
  const q = doc?.quality;

  // ---- summary sections
  const shipment: Obj = { ...(doc?.shipment ?? {}) };
  delete shipment.tracking_number; // shown in the header
  if (typeof shipment.tracking_check_digit_valid === "boolean") {
    shipment.tracking_check_digit_valid = shipment.tracking_check_digit_valid ? "valid" : "does not match the carrier's formula";
  }
  const shipmentRows = toRows(
    shipment,
    {
      tracking_check_digit_valid: "Check digit",
      tracking_found_via: "Number found in",
      other_tracking_numbers: "Other tracking numbers",
    },
    ["service", "ship_date"]
  );
  const packageRows = toRows(doc?.package, {}, ["weight", "dimensions"]);
  const refRows: Row[] = Object.entries(doc?.references ?? {}).map(([k, v]) => [k, v] as const);
  const otherRows: Row[] = (doc?.other_fields ?? []).map((u) => [u.label, u.value] as const);
  const barcodes = doc?.barcodes ?? [];
  const textSource = doc?.source?.text_read_by ?? "";

  let body: ReactNode;
  if (!doc) {
    body = error ? null : (
      <p className="flex items-center gap-1.5 py-6 text-sm text-slate-400">
        <Loader2 size={14} className="animate-spin" /> Loading this label…
      </p>
    );
  } else if (tab === "summary") {
    body = (
      <div className="space-y-6">
        <div className="grid gap-6 sm:grid-cols-2">
          <Party title="From" p={doc.sender} />
          <Party title="To" p={doc.recipient} />
        </div>
        <Spec title="Shipment" rows={shipmentRows} />
        <Spec title="Package" rows={packageRows} />
        <Spec title="References" rows={refRows} />
        <Spec title="Customs" rows={toRows(doc.customs)} />
        <Spec title="Routing" rows={toRows(doc.routing)} />
        {barcodes.length > 0 && (
          <section>
            <h4 className="mb-2 text-sm font-semibold text-slate-700 dark:text-slate-200">Barcodes</h4>
            <ul className="space-y-2">
              {barcodes.map((b, i) => (
                <li key={`${b.value}-${i}`}>
                  <p className="break-all font-mono text-sm text-slate-800 dark:text-slate-100">{b.value}</p>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    {[b.format, b.type, b.note].filter(Boolean).join(", ") || "Unrecognised barcode"}
                  </p>
                </li>
              ))}
            </ul>
          </section>
        )}
        <Spec title="Other fields on the label" rows={otherRows} />
      </div>
    );
  } else if (tab === "json") {
    body = (
      <div>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
            <input
              type="checkbox"
              checked={includeText}
              onChange={(e) => setIncludeText(e.target.checked)}
              className={`rounded ${focusRing}`}
            />
            Include source text
          </label>
          <button
            type="button"
            onClick={copyJson}
            className={`flex items-center gap-1.5 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800 ${focusRing}`}
          >
            {copied ? <Check size={12} /> : <Copy size={12} />} {copied ? "Copied" : "Copy JSON"}
          </button>
        </div>
        <JsonView text={jsonText} />
      </div>
    );
  } else {
    body = (
      <div className="space-y-5">
        <section>
          <h4 className="mb-1 text-sm font-semibold text-slate-700 dark:text-slate-200">Text read from the file</h4>
          <p className="mb-2 text-xs text-slate-500 dark:text-slate-400">
            {/ocr/i.test(textSource)
              ? "Read from the image with OCR, so small misreadings are possible."
              : "Read directly from the PDF's own text."}
          </p>
          <pre className="max-h-72 overflow-auto whitespace-pre-wrap rounded-lg bg-slate-50 p-3 text-xs text-slate-600 dark:bg-slate-800 dark:text-slate-300">
            {doc.raw_text || "No text was found."}
          </pre>
        </section>
        {(doc.other_text?.length ?? 0) > 0 && (
          <section>
            <h4 className="mb-1 text-sm font-semibold text-slate-700 dark:text-slate-200">Lines not matched to a field</h4>
            <ul className="max-h-40 space-y-0.5 overflow-auto rounded-lg bg-slate-50 p-3 font-mono text-xs text-slate-600 dark:bg-slate-800 dark:text-slate-300">
              {doc.other_text?.map((t, i) => (
                <li key={`${t}-${i}`}>{t}</li>
              ))}
            </ul>
          </section>
        )}
      </div>
    );
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 px-4" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Label details"
        className="flex max-h-[90vh] w-full max-w-2xl flex-col rounded-xl bg-white shadow-xl dark:bg-slate-900"
        onClick={(e) => e.stopPropagation()}
      >
        {/* header: what this label is */}
        <div className="flex items-start justify-between gap-3 px-5 pb-3 pt-5">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className={`inline-block rounded-md px-2 py-0.5 text-xs font-semibold ${carrierBadgeClass(carrierName)}`}>
                {carrierName}
              </span>
              {doc?.carrier?.detected_from && (
                <span className="text-xs text-slate-400">
                  identified from {doc.carrier.detected_from}
                  {typeof doc.carrier.confidence === "number" ? ` (${Math.round(doc.carrier.confidence * 100)}% sure)` : ""}
                </span>
              )}
            </div>
            <p className="mt-1.5 break-all font-mono text-base font-medium text-slate-900 dark:text-slate-50">
              {tracking ?? "No tracking number found"}
            </p>
            <p className="text-xs text-slate-400">
              {label.filename}
              {pageNote ? `, ${pageNote}` : ""}
            </p>
          </div>
          <button
            onClick={onClose}
            className={`shrink-0 rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 dark:hover:bg-slate-800 ${focusRing}`}
            aria-label="Close"
          >
            <X size={16} />
          </button>
        </div>

        {q?.status && (
          <div className={`mx-5 mb-3 rounded-lg px-3 py-2 text-xs ${STATUS_STYLE[q.status] ?? STATUS_STYLE.review}`}>
            <p className="font-medium">
              {STATUS_TEXT[q.status] ?? q.status}
              {typeof q.confidence === "number" ? `, score ${Math.round(q.confidence * 100)}%` : ""}{" "}
              <span className="font-normal opacity-70">(an estimate, not a guarantee)</span>
            </p>
            {[...(q.conflicts ?? []), ...(q.warnings ?? [])].map((w) => (
              <p key={w} className="mt-1 flex items-start gap-1.5">
                <AlertTriangle size={12} className="mt-0.5 shrink-0" />
                <span>{w}</span>
              </p>
            ))}
          </div>
        )}

        {/* tabs */}
        <div role="tablist" aria-label="Label views" className="flex gap-4 border-b border-slate-200 px-5 dark:border-slate-700">
          {TABS.map((t) => (
            <button
              key={t.id}
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => setTab(t.id)}
              className={`-mb-px border-b-2 pb-2 text-sm font-medium ${focusRing} ${
                tab === t.id
                  ? "border-blue-600 text-blue-700 dark:border-blue-400 dark:text-blue-300"
                  : "border-transparent text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
              }`}
            >
              {t.name}
            </button>
          ))}
        </div>

        {/* body: scrolls on its own, header and footer stay put */}
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          {error && (
            <p className="mb-3 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-950/30 dark:text-red-400">
              {error}
            </p>
          )}
          {body}
        </div>

        {/* footer: actions for this one label */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 px-5 py-3 dark:border-slate-700">
          <button
            onClick={handleDelete}
            disabled={deleting}
            className={`flex items-center gap-1.5 rounded-md px-2 py-1.5 text-xs font-medium text-red-600 hover:bg-red-50 disabled:opacity-50 dark:hover:bg-red-950/30 ${focusRing}`}
          >
            {deleting ? <Loader2 size={12} className="animate-spin" /> : <Trash2 size={12} />} Delete
          </button>
          <div className="flex items-center gap-2">
            <a
              href={getLabelFileUrl(label.id)}
              target="_blank"
              rel="noreferrer"
              className={`flex items-center gap-1.5 rounded-md border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800 ${focusRing}`}
            >
              <ExternalLink size={12} /> View original file
            </a>
            <a
              href={`${LABEL_SERVICE_URL}/labels/${label.id}/docx`}
              className={`flex items-center gap-1.5 rounded-md border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800 ${focusRing}`}
              title="Editable Word file with real tables"
            >
              <Download size={12} /> Download Word
            </a>
            <a href={downloadHref} className={primaryLinkClass(Boolean(doc))} aria-disabled={!doc}>
              <Download size={12} /> Download JSON
            </a>
          </div>
        </div>
      </div>
    </div>
  );
}
