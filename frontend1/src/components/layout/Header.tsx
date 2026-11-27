import { FileStack } from "lucide-react";
import { BRAND } from "../../lib/brand";
import { Logo } from "../brand/Logo";

export function Header() {
  return (
    <header className="sticky top-0 z-40 border-b border-slate-200/80 bg-white/85 backdrop-blur dark:border-slate-800 dark:bg-slate-950/85">
      <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-3">
        <div className="flex items-center gap-4">
          <Logo />
          <div className="hidden h-8 w-px bg-slate-200 dark:bg-slate-700 sm:block" />
          <div className="hidden items-center gap-2.5 sm:flex">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-blue-600 to-indigo-600 shadow-sm">
              <FileStack size={16} className="text-white" />
            </div>
            <div className="leading-tight">
              <h1 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                {BRAND.productName}
              </h1>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">{BRAND.tagline}</p>
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-[11px] font-medium text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
          <span className="relative flex h-2 w-2">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />
            <span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-500" />
          </span>
          Live
        </div>
      </div>
    </header>
  );
}
