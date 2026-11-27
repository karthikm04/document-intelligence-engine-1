import { Check, CircleDashed, CircleDot } from "lucide-react";
import { PIPELINE_STAGES } from "../../lib/types";

interface PipelineStatusProps {
  status: string;
}

const STAGE_LABELS: Record<string, string> = {
  uploaded: "Uploaded",
  classified: "Classified",
  extracted: "Extracted",
  chunked: "Chunked",
};

/** Renders the real pipeline stages against the document's actual
 * `status` field (written by workflow-engine as each Kafka stage
 * completes). "status" IS the last completed stage — nothing here
 * is simulated or interpolated. */
export function PipelineStatus({ status }: PipelineStatusProps) {
  const currentIndex = PIPELINE_STAGES.indexOf(status as (typeof PIPELINE_STAGES)[number]);
  const isError = status === "error";

  return (
    <div className="flex items-center gap-1">
      {PIPELINE_STAGES.map((stage, i) => {
        const done = currentIndex >= i;
        const isNext = !done && i === currentIndex + 1;

        return (
          <div key={stage} className="flex items-center">
            <div
              className="flex items-center gap-1.5 rounded-full px-2 py-1 text-xs font-medium"
              title={STAGE_LABELS[stage] ?? stage}
            >
              {done ? (
                <Check size={13} className="text-emerald-500" />
              ) : isNext && !isError ? (
                <CircleDot size={13} className="text-blue-500 animate-pulse" />
              ) : (
                <CircleDashed size={13} className="text-slate-300 dark:text-slate-600" />
              )}
              <span
                className={
                  done
                    ? "text-emerald-600 dark:text-emerald-400"
                    : isNext && !isError
                    ? "text-blue-600 dark:text-blue-400"
                    : "text-slate-400 dark:text-slate-600"
                }
              >
                {STAGE_LABELS[stage] ?? stage}
              </span>
            </div>
            {i < PIPELINE_STAGES.length - 1 && (
              <div
                className={`h-px w-3 ${done ? "bg-emerald-400" : "bg-slate-200 dark:bg-slate-700"}`}
              />
            )}
          </div>
        );
      })}
    </div>
  );
}
