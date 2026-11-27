import { FORMS_SERVICE_URL } from "./config";

export interface FormCheck {
  name: string;
  ok: boolean | null;
  detail: string;
}

export interface FormItem {
  line?: number;
  qty?: number | string;
  unit?: string;
  weight?: number | string;
  packages?: number | string;
  description?: string;
  hs?: string;
  origin?: string;
  unit_value?: number | string;
  total?: number | string;
}

export interface FormParty {
  company?: string | null;
  contact?: string;
  phone?: string;
  email?: string;
  tax_id?: string;
  eori?: string;
  country?: string;
  lines?: string[];
  address?: string[];
}

export interface FormData {
  doc_type: string;
  pages?: number;
  header: Record<string, string>;
  totals: Record<string, string>;
  parties: Record<string, FormParty>;
  items: FormItem[];
  checks: FormCheck[];
  confidence: number;
  status: string;
}

export interface FormSummary {
  id: string;
  filename: string;
  status: string;
  doc_type: string;
  confidence: number;
  waybill: string | null;
  invoice_no: string | null;
  corrected: boolean;
  items?: number;
  created_at: string;
}

export interface FormRecord extends FormSummary {
  data: FormData;
}

async function check(res: Response): Promise<Response> {
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : detail;
    } catch {
      /* body was not JSON */
    }
    throw new Error(detail);
  }
  return res;
}

export async function listForms(): Promise<FormSummary[]> {
  const res = await check(await fetch(`${FORMS_SERVICE_URL}/forms`));
  return res.json();
}

export async function getForm(id: string): Promise<FormRecord> {
  const res = await check(await fetch(`${FORMS_SERVICE_URL}/forms/${id}`));
  return res.json();
}

export async function uploadForm(file: File): Promise<FormRecord> {
  const body = new FormData();
  body.append("file", file);
  const res = await check(
    await fetch(`${FORMS_SERVICE_URL}/forms`, { method: "POST", body })
  );
  return res.json();
}

export async function saveForm(
  id: string,
  data: Pick<FormData, "header" | "totals" | "parties" | "items">
): Promise<FormRecord> {
  const res = await check(
    await fetch(`${FORMS_SERVICE_URL}/forms/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    })
  );
  return res.json();
}

export async function deleteForm(id: string): Promise<void> {
  await check(await fetch(`${FORMS_SERVICE_URL}/forms/${id}`, { method: "DELETE" }));
}

export type FormDownload = "docx" | "replica" | "layout" | "data" | "full" | "xlsx" | "file";

export function formDownloadUrl(id: string, kind: FormDownload): string {
  const base = `${FORMS_SERVICE_URL}/forms/${id}`;
  switch (kind) {
    case "docx":
      return `${base}/docx`;
    case "replica":
      return `${base}/replica.docx`;
    case "layout":
      return `${base}/layout.json`;
    case "data":
      return `${base}/json?view=data&download=true`;
    case "full":
      return `${base}/json?view=full&download=true`;
    case "xlsx":
      return `${base}/xlsx`;
    default:
      return `${base}/file`;
  }
}
