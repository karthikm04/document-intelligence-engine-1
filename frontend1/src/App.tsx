import { useState } from "react";
import { FileText, Package, ScrollText, UploadCloud, Search, CheckCircle2 } from "lucide-react";
import { Header } from "./components/layout/Header";
import { UploadZone } from "./components/upload/UploadZone";
import { DocumentList } from "./components/documents/DocumentList";
import { SearchPanel } from "./components/search/SearchPanel";
import { LabelsPanel } from "./components/labels/LabelsPanel";
import { FormsPanel } from "./components/forms/FormsPanel";
import { useDocuments } from "./hooks/useDocuments";
import { BRAND } from "./lib/brand";

type Tab = "documents" | "labels" | "forms";

const TABS: { id: Tab; label: string; icon: typeof FileText }[] = [
  { id: "documents", label: "Documents", icon: FileText },
  { id: "labels", label: "Shipping labels", icon: Package },
  { id: "forms", label: "Forms", icon: ScrollText },
];

function Card({
  title,
  subtitle,
  icon: Icon,
  right,
  children,
}: {
  title: string;
  subtitle?: string;
  icon: typeof FileText;
  right?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900/60">
      <div className="mb-4 flex items-start justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-blue-50 text-blue-600 dark:bg-blue-950/40 dark:text-blue-300">
            <Icon size={17} />
          </div>
          <div>
            <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">{title}</h2>
            {subtitle && <p className="text-xs text-slate-500 dark:text-slate-400">{subtitle}</p>}
          </div>
        </div>
        {right}
      </div>
      {children}
    </section>
  );
}

function App() {
  const { documents, isLoading, error, refresh } = useDocuments();
  const [tab, setTab] = useState<Tab>("documents");
  const completed = documents.filter((d) => d.status === "chunked").length;
  const inProgress = documents.length - completed;

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-slate-950">
      <Header />

      <section className="border-b border-slate-200 bg-gradient-to-br from-slate-900 via-slate-900 to-blue-950 text-white dark:border-slate-800">
        <div className="mx-auto flex max-w-6xl flex-col gap-6 px-6 py-10 md:flex-row md:items-end md:justify-between">
          <div className="max-w-xl">
            <p className="mb-2 text-xs font-medium uppercase tracking-widest text-blue-300">
              {BRAND.companyName}
            </p>
            <h2 className="text-3xl font-semibold leading-tight tracking-tight">
              Turn documents into structured, searchable data.
            </h2>
            <p className="mt-3 text-sm text-slate-300">
              Classify, extract, and search PDFs, shipping labels and customs forms — then export
              to Word or PowerPoint in one click.
            </p>
          </div>
          <div className="grid grid-cols-3 gap-3">
            {[
              { label: "Documents", value: documents.length, icon: FileText },
              { label: "Processed", value: completed, icon: CheckCircle2 },
              { label: "In progress", value: inProgress, icon: UploadCloud },
            ].map((s) => (
              <div
                key={s.label}
                className="min-w-[96px] rounded-xl border border-white/10 bg-white/5 px-4 py-3 backdrop-blur"
              >
                <s.icon size={14} className="mb-1.5 text-blue-300" />
                <p className="text-2xl font-semibold tabular-nums">{s.value}</p>
                <p className="text-[11px] text-slate-300">{s.label}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <main className="mx-auto max-w-6xl px-6 py-8">
        <nav className="mb-6 inline-flex gap-1 rounded-xl border border-slate-200 bg-white p-1 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors ${
                tab === t.id
                  ? "bg-blue-600 text-white shadow-sm"
                  : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
            >
              <t.icon size={15} />
              {t.label}
            </button>
          ))}
        </nav>

        {tab === "documents" && (
          <div className="space-y-6">
            <div className="grid gap-6 lg:grid-cols-2">
              <Card title="Upload" subtitle="Add a PDF to start the pipeline" icon={UploadCloud}>
                <UploadZone onUploaded={() => refresh()} />
              </Card>
              <Card title="Semantic search" subtitle="Find answers across processed documents" icon={Search}>
                <SearchPanel />
              </Card>
            </div>

            <Card
              title="Documents"
              subtitle="Live pipeline status and exports"
              icon={FileText}
              right={
                <p className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                  {documents.length} document{documents.length === 1 ? "" : "s"}
                </p>
              }
            >
              <DocumentList
                documents={documents}
                isLoading={isLoading}
                error={error}
                onChanged={refresh}
              />
            </Card>
          </div>
        )}

        {tab === "labels" && (
          <Card title="Shipping labels" subtitle="Tracking, carrier and address extraction" icon={Package}>
            <LabelsPanel />
          </Card>
        )}

        {tab === "forms" && (
          <Card title="Forms" subtitle="Commercial invoices and customs forms" icon={ScrollText}>
            <FormsPanel />
          </Card>
        )}
      </main>

      <footer className="mx-auto max-w-6xl px-6 pb-8 text-center text-xs text-slate-400">
        © {new Date().getFullYear()} {BRAND.companyName}
      </footer>
    </div>
  );
}

export default App;
