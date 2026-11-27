import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  FileJson,
  FileText,
  Loader2,
  MinusCircle,
  Table2,
  Trash2,
  UploadCloud,
  XCircle,
} from "lucide-react";
import {
  deleteForm,
  formDownloadUrl,
  getForm,
  listForms,
  saveForm,
  uploadForm,
} from "../../lib/formsApi";
import type {
  FormData,
  FormDownload,
  FormItem,
  FormRecord,
  FormSummary,
} from "../../lib/formsApi";

const HEADER_FIELDS = [
  "waybill", "shipment_id", "ship_date", "invoice_no", "po_no", "incoterm",
  "purpose", "currency", "payment_terms", "bill_of_lading",
];
const TOTAL_FIELDS = [
  "subtotal", "line_total", "discount", "freight", "insurance", "packing",
  "handling", "other", "total", "packages", "units", "net_weight", "gross_weight",
];
const PARTY_FIELDS = ["company", "contact", "phone", "email", "tax_id", "eori", "country"] as const;
const ITEM_COLUMNS = [
  "qty", "unit", "weight", "description", "hs", "origin", "unit_value", "total",
] as const;

const STATUS_CLASSES: Record<string, string> = {
  ok: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300",
  corrected: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300",
  review: "bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300",
  "corrected-with-warnings": "bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300",
  unsupported: "bg-red-50 text-red-700 dark:bg-red-950/40 dark:text-red-300",
};

const INPUT =
  "w-full rounded-md border border-slate-200 bg-white px-2 py-1 text-xs text-slate-800 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100";
const BTN =
  "flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-xs font-medium text-slate-600 transition-colors hover:border-blue-300 hover:text-blue-600 dark:border-slate-700 dark:text-slate-300";

function StatusBadge({ status }: { status: string }) {
  return (
    <span
      className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
        STATUS_CLASSES[status] ?? "bg-slate-100 text-slate-600"
      }`}
    >
      {status}
    </span>
  );
}

function Download({ id, kind, label, icon, title }: {
  id: string;
  kind: FormDownload;
  label: string;
  icon: React.ReactNode;
  title: string;
}) {
  return (
    <a href={formDownloadUrl(id, kind)} target="_blank" rel="noreferrer" title={title} className={BTN}>
      {icon} {label}
    </a>
  );
}

function FormDetail({ record, onChanged, onDeleted }: {
  record: FormRecord;
  onChanged: (r: FormRecord) => void;
  onDeleted: () => void;
}) {
  const [data, setData] = useState<FormData>(record.data);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const setHeader = (k: string, v: string) =>
    setData((d) => ({ ...d, header: { ...d.header, [k]: v } }));
  const setTotal = (k: string, v: string) =>
    setData((d) => ({ ...d, totals: { ...d.totals, [k]: v } }));
  const setParty = (role: string, k: string, v: string) =>
    setData((d) => ({ ...d, parties: { ...d.parties, [role]: { ...d.parties[role], [k]: v } } }));
  const setPartyLines = (role: string, v: string) => {
    const lines = v.split("\n");
    setData((d) => ({ ...d, parties: { ...d.parties, [role]: { ...d.parties[role], lines, address: lines } } }));
  };
  const setItem = (idx: number, k: keyof FormItem, v: string) =>
    setData((d) => ({ ...d, items: d.items.map((it, i) => (i === idx ? { ...it, [k]: v } : it)) }));

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const clean = (o: Record<string, string>) =>
        Object.fromEntries(Object.entries(o).filter(([, v]) => String(v ?? "").trim() !== ""));
      const parties = Object.fromEntries(
        Object.entries(data.parties).map(([role, p]) => [
          role,
          { ...p, lines: (p.lines ?? []).filter((l) => l.trim() !== ""), address: (p.lines ?? []).filter((l) => l.trim() !== "") },
        ])
      );
      onChanged(await saveForm(record.id, { header: clean(data.header), totals: clean(data.totals), parties, items: data.items }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (!window.confirm("Delete this form?")) return;
    await deleteForm(record.id);
    onDeleted();
  };

  return (
    <div className="mt-4 rounded-lg border border-slate-200 p-4 dark:border-slate-800">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">{record.filename}</h3>
        <StatusBadge status={record.status} />
        <span className="text-xs text-slate-400">
          {Math.round((record.confidence ?? 0) * 100)}% checks passed · {data.pages ?? 1} page(s)
        </span>
        <span className="flex-1" />
        <Download id={record.id} kind="docx" label="Editable Word" icon={<FileText size={12} />}
          title="Clean Word file with real tables: shipment details, parties, items, totals; edit anything" />
        <Download id={record.id} kind="replica" label="Exact-look DOCX" icon={<FileText size={12} />}
          title="Layout copy with the same boxes and positions (floating text; best viewed in LibreOffice)" />
        <Download id={record.id} kind="layout" label="Layout JSON" icon={<FileJson size={12} />}
          title="Everything on every page with exact positions" />
        <Download id={record.id} kind="data" label="Data JSON" icon={<FileJson size={12} />}
          title="Extracted fields, items, totals and checks" />
        <Download id={record.id} kind="full" label="Full JSON" icon={<FileJson size={12} />}
          title="Data and layout in one file" />
        <Download id={record.id} kind="xlsx" label="Excel" icon={<Table2 size={12} />} title="Summary, items and checks" />
        <button type="button" onClick={remove} className={BTN} title="Delete"><Trash2 size={12} /></button>
      </div>

      <h4 className="mb-1 mt-4 text-xs font-semibold uppercase tracking-wide text-slate-500">Checks</h4>
      <ul className="space-y-0.5 text-xs">
        {data.checks.map((c) => (
          <li key={c.name} className="flex items-start gap-1.5">
            {c.ok === true && <CheckCircle2 size={13} className="mt-0.5 text-emerald-600" />}
            {c.ok === false && <XCircle size={13} className="mt-0.5 text-red-600" />}
            {c.ok === null && <MinusCircle size={13} className="mt-0.5 text-slate-400" />}
            <span className="text-slate-700 dark:text-slate-200">{c.name.replace(/_/g, " ")}</span>
            <span className="text-slate-400">— {c.detail}</span>
          </li>
        ))}
      </ul>

      <h4 className="mb-1 mt-4 text-xs font-semibold uppercase tracking-wide text-slate-500">Shipment</h4>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        {HEADER_FIELDS.map((k) => (
          <label key={k} className="text-[11px] text-slate-500">
            {k.replace(/_/g, " ")}
            <input className={INPUT} value={data.header[k] ?? ""} onChange={(e) => setHeader(k, e.target.value)} />
          </label>
        ))}
      </div>

      {Object.entries(data.parties).map(([role, p]) => (
        <div key={role}>
          <h4 className="mb-1 mt-4 text-xs font-semibold uppercase tracking-wide text-slate-500">{role}</h4>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {PARTY_FIELDS.map((k) => (
              <label key={k} className="text-[11px] text-slate-500">
                {k.replace(/_/g, " ")}
                <input className={INPUT} value={(p[k] as string | undefined) ?? ""} onChange={(e) => setParty(role, k, e.target.value)} />
              </label>
            ))}
          </div>
          <label className="mt-2 block text-[11px] text-slate-500">
            address lines (one per line)
            <textarea className={`${INPUT} h-20`} value={(p.lines ?? []).join("\n")} onChange={(e) => setPartyLines(role, e.target.value)} />
          </label>
        </div>
      ))}

      <h4 className="mb-1 mt-4 text-xs font-semibold uppercase tracking-wide text-slate-500">
        Items ({data.items.length})
      </h4>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr>
              {ITEM_COLUMNS.map((c) => (
                <th key={c} className="px-1 py-1 text-left font-medium text-slate-500">{c.replace(/_/g, " ")}</th>
              ))}
              <th />
            </tr>
          </thead>
          <tbody>
            {data.items.map((it, idx) => (
              <tr key={idx}>
                {ITEM_COLUMNS.map((c) => (
                  <td key={c} className="px-0.5 py-0.5">
                    <input
                      className={INPUT}
                      style={{ minWidth: c === "description" ? 220 : 64 }}
                      value={String(it[c] ?? "")}
                      onChange={(e) => setItem(idx, c, e.target.value)}
                    />
                  </td>
                ))}
                <td>
                  <button type="button" className={BTN}
                    onClick={() => setData((d) => ({ ...d, items: d.items.filter((_, i) => i !== idx) }))}>✕</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <button type="button" className={`${BTN} mt-2`} onClick={() => setData((d) => ({ ...d, items: [...d.items, {}] }))}>
        + Add item
      </button>

      <h4 className="mb-1 mt-4 text-xs font-semibold uppercase tracking-wide text-slate-500">Totals</h4>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {TOTAL_FIELDS.map((k) => (
          <label key={k} className="text-[11px] text-slate-500">
            {k.replace(/_/g, " ")}
            <input className={INPUT} value={data.totals[k] ?? ""} onChange={(e) => setTotal(k, e.target.value)} />
          </label>
        ))}
      </div>

      <div className="mt-4 flex items-center gap-3">
        <button type="button" onClick={save} disabled={saving}
          className="rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50">
          {saving ? "Saving…" : "Save correction"}
        </button>
        {error && <span className="text-xs text-red-600">{error}</span>}
        <span className="text-xs text-slate-400">Saving re-runs the checks and keeps your correction for training.</span>
      </div>
    </div>
  );
}

export function FormsPanel() {
  const [forms, setForms] = useState<FormSummary[]>([]);
  const [selected, setSelected] = useState<FormRecord | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isUploading, setIsUploading] = useState(false);
  const [isDragOver, setIsDragOver] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setForms(await listForms());
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not reach the forms service");
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    listForms()
      .then((list) => {
        if (!cancelled) {
          setForms(list);
          setIsLoading(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Could not reach the forms service");
          setIsLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const upload = async (files: FileList | File[]) => {
    setIsUploading(true);
    setError(null);
    try {
      let last: FormRecord | null = null;
      for (const f of Array.from(files)) last = await uploadForm(f);
      if (last) setSelected(last);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setIsUploading(false);
    }
  };

  const open = async (id: string) => {
    try {
      setSelected(await getForm(id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open form");
    }
  };

  return (
    <div>
      <label
        onDragOver={(e) => { e.preventDefault(); setIsDragOver(true); }}
        onDragLeave={() => setIsDragOver(false)}
        onDrop={(e) => { e.preventDefault(); setIsDragOver(false); if (e.dataTransfer.files.length) void upload(e.dataTransfer.files); }}
        className={`flex cursor-pointer flex-col items-center gap-1 rounded-lg border-2 border-dashed p-6 text-center text-xs transition-colors ${
          isDragOver ? "border-blue-500 text-blue-600" : "border-slate-200 text-slate-400 dark:border-slate-700"
        }`}
      >
        {isUploading ? <Loader2 size={20} className="animate-spin" /> : <UploadCloud size={20} />}
        <span>{isUploading ? "Reading the form…" : "Drop a commercial invoice / customs form here, or click to choose (PDF, PNG, JPG)"}</span>
        <input type="file" accept=".pdf,.png,.jpg,.jpeg" multiple className="hidden"
          onChange={(e) => { if (e.target.files?.length) void upload(e.target.files); e.target.value = ""; }} />
      </label>

      {error && (
        <p className="mt-3 flex items-center gap-1.5 text-xs text-red-600"><AlertTriangle size={13} /> {error}</p>
      )}

      <div className="mt-4 space-y-1">
        {isLoading && <p className="text-xs text-slate-400">Loading…</p>}
        {!isLoading && forms.length === 0 && !error && <p className="text-xs text-slate-400">No forms yet.</p>}
        {forms.map((f) => (
          <div key={f.id}
            className={`flex w-full items-center gap-2 rounded-md border bg-white text-xs transition-colors dark:bg-transparent ${
              selected?.id === f.id ? "border-blue-400" : "border-slate-200 hover:border-slate-300 dark:border-slate-800"
            }`}>
            <button type="button" onClick={() => void open(f.id)}
              className="flex min-w-0 flex-1 items-center gap-2 px-3 py-2 text-left">
              <span className="truncate font-medium text-slate-800 dark:text-slate-100">{f.filename}</span>
              <StatusBadge status={f.status} />
              <span className="flex-1" />
              <span className="shrink-0 text-slate-400">{f.waybill ?? "no tracking"} · {f.items ?? 0} items · {Math.round((f.confidence ?? 0) * 100)}%</span>
            </button>
            <button type="button" title="Delete form" aria-label={`Delete ${f.filename}`}
              onClick={async () => {
                if (!window.confirm(`Delete "${f.filename}"?`)) return;
                try {
                  await deleteForm(f.id);
                  if (selected?.id === f.id) setSelected(null);
                  await refresh();
                } catch (err) {
                  setError(err instanceof Error ? err.message : "Delete failed");
                }
              }}
              className="mr-2 flex shrink-0 items-center gap-1 rounded-md border border-red-200 px-2 py-1 font-medium text-red-600 hover:bg-red-50 dark:border-red-900/60 dark:text-red-400 dark:hover:bg-red-950/30">
              <Trash2 size={12} /> Delete
            </button>
          </div>
        ))}
      </div>

      {selected && (
        <FormDetail
          key={`${selected.id}-${selected.status}-${selected.confidence}`}
          record={selected}
          onChanged={(r) => { setSelected(r); void refresh(); }}
          onDeleted={() => { setSelected(null); void refresh(); }}
        />
      )}
    </div>
  );
}
