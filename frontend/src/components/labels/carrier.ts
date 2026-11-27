// Badge colours for the carrier chip in the label views.
// Returns Tailwind classes; unknown carriers get a neutral grey.
export function carrierBadgeClass(carrier?: string | null): string {
  const c = (carrier ?? "").toLowerCase();
  if (c.includes("dhl")) return "bg-yellow-100 text-yellow-800";
  if (c.includes("fedex")) return "bg-purple-100 text-purple-800";
  if (c.includes("ups")) return "bg-amber-100 text-amber-900";
  if (c.includes("usps")) return "bg-blue-100 text-blue-800";
  return "bg-slate-100 text-slate-700";
}
