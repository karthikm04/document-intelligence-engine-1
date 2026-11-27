import { useState } from "react";
import { Header } from "./components/layout/Header";
import { UploadZone } from "./components/upload/UploadZone";
import { DocumentList } from "./components/documents/DocumentList";
import { SearchPanel } from "./components/search/SearchPanel";
import { LabelsPanel } from "./components/labels/LabelsPanel";
import { FormsPanel } from "./components/forms/FormsPanel";
import { useDocuments } from "./hooks/useDocuments";

type Tab = "documents" | "labels" | "forms";

const TABS: { id: Tab; label: string }[] = [
  { id: "documents", label: "Documents" },
  { id: "labels", label: "Shipping labels" },
  { id: "forms", label: "Forms" },
];

function App() {
  const { documents, isLoading, error, refresh } = useDocuments();
  const [tab, setTab] = useState<Tab>("documents");

  return (
    <div className="min-h-screen bg-white dark:bg-slate-950">
      <Header />

      <main className="mx-auto max-w-3xl px-6 py-10">
        <nav className="mb-8 flex gap-1 border-b border-slate-100 dark:border-slate-800">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium transition-colors ${
                tab === t.id
                  ? "border-blue-600 text-blue-600"
                  : "border-transparent text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
              }`}
            >
              {t.label}
            </button>
          ))}
        </nav>

        {tab === "documents" && (
          <>
            <section className="mb-10">
              <h2 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-200">
                Upload
              </h2>
              <UploadZone onUploaded={() => refresh()} />
            </section>

            <section className="mb-10">
              <h2 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-200">
                Search
              </h2>
              <SearchPanel />
            </section>

            <section>
              <div className="mb-3 flex items-center justify-between">
                <h2 className="text-sm font-semibold text-slate-700 dark:text-slate-200">
                  Documents
                </h2>
                <p className="text-xs text-slate-400">
                  {documents.length} document{documents.length === 1 ? "" : "s"}
                </p>
              </div>
              <DocumentList documents={documents} isLoading={isLoading} error={error} />
            </section>
          </>
        )}

        {tab === "labels" && (
          <section>
            <h2 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-200">
              Shipping labels
            </h2>
            <LabelsPanel />
          </section>
        )}

        {tab === "forms" && (
          <section>
            <h2 className="mb-3 text-sm font-semibold text-slate-700 dark:text-slate-200">
              Forms
            </h2>
            <FormsPanel />
          </section>
        )}
      </main>
    </div>
  );
}

export default App;
