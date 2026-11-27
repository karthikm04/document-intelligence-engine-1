import { FileStack } from "lucide-react";
import { API_GATEWAY_URL } from "../../lib/config";

export function Header() {
  return (
    <header className="flex items-center justify-between border-b border-slate-100 px-6 py-4 dark:border-slate-800">
      <div className="flex items-center gap-2">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600">
          <FileStack size={16} className="text-white" />
        </div>
        <div>
          <h1 className="text-sm font-semibold text-slate-800 dark:text-slate-100">
            Document Pipeline
          </h1>
          <p className="text-xs text-slate-400">Upload, track, and export PDFs</p>
        </div>
      </div>
      <p className="text-xs text-slate-300 dark:text-slate-600">{API_GATEWAY_URL}</p>
    </header>
  );
}
