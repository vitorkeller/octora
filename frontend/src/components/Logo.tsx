import { cn } from "@/lib/utils";

/** Marca da octora: O com cinco tentáculos estilizados. */
export function Logo({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 40 40"
      fill="none"
      stroke="currentColor"
      strokeWidth="5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={cn("size-6", className)}
      aria-hidden="true"
    >
      {/* Corpo circular */}
      <circle cx="20" cy="16" r="13" />
    </svg>
  );
}
