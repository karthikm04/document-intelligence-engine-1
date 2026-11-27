import { useState } from "react";
import { ImagePlus } from "lucide-react";
import { BRAND } from "../../lib/brand";

/** Renders the company logo from BRAND.logoSrc (see src/lib/brand.ts).
 * If the file is missing, shows a tidy placeholder so the layout is
 * already correct when the real logo is dropped in later. */
export function Logo({ className = "h-9" }: { className?: string }) {
  const [failed, setFailed] = useState(false);

  if (failed) {
    return (
      <div
        className={`flex ${className} min-w-[120px] items-center justify-center gap-1.5 rounded-lg border border-dashed border-slate-300 px-3 text-[11px] font-medium tracking-wide text-slate-400 dark:border-slate-600`}
        title="Replace frontend/public/logo.png with your logo (see src/lib/brand.ts)"
      >
        <ImagePlus size={14} /> YOUR LOGO
      </div>
    );
  }

  return (
    <img
      src={BRAND.logoSrc}
      alt={`${BRAND.companyName} logo`}
      className={`${className} w-auto object-contain`}
      onError={() => setFailed(true)}
    />
  );
}
