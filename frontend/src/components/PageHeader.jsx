// The header every screen shares: icon, module label, title and description on the left; the
// search box and the date range on the top right, the report and record actions under them.
export default function PageHeader({ icon: Icon, eyebrow = "Surveillance", title, description, filters, actions, testId }) {
  return (
    <header className="relative flex flex-wrap items-start justify-between gap-x-8 gap-y-4" data-testid={testId || "page-header"}>
      <div className="flex items-start gap-4 min-w-0">
        {Icon && (
          <span className="nx-icon-tile mt-1" aria-hidden>
            <Icon />
          </span>
        )}
        <div className="min-w-0">
          <div className="nx-eyebrow">{eyebrow}</div>
          <h1 className="nx-title text-[1.9rem] leading-tight mt-1">{title}</h1>
          {description && <p className="text-[0.88rem] text-slate-500 mt-1.5 max-w-[46rem]">{description}</p>}
        </div>
      </div>
      {(filters || actions) && (
        <div className="flex flex-col items-end gap-2.5 ml-auto">
          {filters && <div className="nx-toolbar" data-testid="page-filters">{filters}</div>}
          {actions && <div className="nx-toolbar" data-testid="page-actions">{actions}</div>}
        </div>
      )}
    </header>
  );
}
