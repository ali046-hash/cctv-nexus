import { Button } from "@/components/ui/button";

export const PAGE_SIZE = 100;

/**
 * Page controls shown under a long table. Shows nothing while everything fits on one page,
 * so the screens look the same as before for short lists.
 */
export default function Pager({ page, total, shown, pageSize = PAGE_SIZE, onPage }) {
  if (total <= pageSize) return null;
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const from = page * pageSize + 1;
  const to = Math.min(total, page * pageSize + shown);
  return (
    <div
      className="flex items-center justify-between gap-3 px-4 py-3 border-t border-slate-200 text-xs text-slate-600"
      data-testid="pager"
    >
      <span>{from}–{to} / {total}</span>
      <div className="flex items-center gap-2">
        <Button type="button" size="sm" variant="outline" disabled={page <= 0}
          onClick={() => onPage(page - 1)} data-testid="pager-prev">
          Önceki
        </Button>
        <span>{page + 1} / {pages}</span>
        <Button type="button" size="sm" variant="outline" disabled={page >= pages - 1}
          onClick={() => onPage(page + 1)} data-testid="pager-next">
          Sonraki
        </Button>
      </div>
    </div>
  );
}
