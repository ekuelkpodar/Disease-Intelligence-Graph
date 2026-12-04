// Sortable, filterable, paginated table (TanStack Table) with CSV export of the filtered rows.
import {
  flexRender, getCoreRowModel, getFilteredRowModel, getPaginationRowModel, getSortedRowModel, useReactTable,
  type ColumnDef, type SortingState,
} from "@tanstack/react-table";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { downloadCsv } from "../lib/csv";
import { fmt } from "../lib/style";

export interface CsvSpec<T> { name: string; header: string[]; row: (r: T) => unknown[] }

export function DataTable<T>({ data, columns, csv, placeholder = "Filter rows", pageSize = 25, toolbar, caption,
  initialSort, initialFilter = "", empty = "No rows match." }: {
  data: T[]; columns: ColumnDef<T, unknown>[]; csv?: CsvSpec<T>; placeholder?: string; pageSize?: number;
  toolbar?: ReactNode; caption: string; initialSort?: SortingState; initialFilter?: string; empty?: ReactNode;
}) {
  const [sorting, setSorting] = useState<SortingState>(initialSort ?? []);
  const [filter, setFilter] = useState(initialFilter);
  const table = useReactTable({
    data, columns, state: { sorting, globalFilter: filter }, onSortingChange: setSorting, onGlobalFilterChange: setFilter,
    getCoreRowModel: getCoreRowModel(), getSortedRowModel: getSortedRowModel(), getFilteredRowModel: getFilteredRowModel(),
    getPaginationRowModel: getPaginationRowModel(), initialState: { pagination: { pageSize } },
    globalFilterFn: "includesString",
  });
  const rows = table.getFilteredRowModel().rows;
  const pg = table.getState().pagination;
  const exportCsv = useMemo(() => csv && (() => downloadCsv(csv.header, rows.map((r) => csv.row(r.original)), csv.name)),
    [csv, rows]);
  // A wide table scrolls sideways inside its card. On a touch screen nothing shows that, so say it when it is true.
  const scroller = useRef<HTMLDivElement>(null);
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const check = () => setWide(el.scrollWidth > el.clientWidth + 2);
    check();
    const ro = new ResizeObserver(check);
    ro.observe(el);
    if (el.firstElementChild) ro.observe(el.firstElementChild);
    return () => ro.disconnect();
  }, []);
  return (
    <div className="min-w-0">
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2">
        <input value={filter} onChange={(e) => { setFilter(e.target.value); table.setPageIndex(0); }}
          placeholder={placeholder} aria-label={`${placeholder} (${caption})`}
          className="min-w-40 flex-1 rounded border border-line px-2 py-1 text-sm" />
        {toolbar}
        <span className="text-xs text-ink2">{fmt(rows.length)} of {fmt(data.length)}</span>
        {exportCsv && <button type="button" onClick={exportCsv}
          className="rounded border border-line px-2 py-1 text-xs text-ink2 hover:border-accent hover:text-accent">CSV</button>}
      </div>
      {wide && <p data-testid="table-scroll-hint" className="border-b border-line bg-panel px-3 py-1 text-xs text-ink2">This table is wider than the screen: scroll it sideways for more columns →</p>}
      <div ref={scroller} className="overflow-x-auto" tabIndex={wide ? 0 : undefined} role={wide ? "group" : undefined} aria-label={wide ? `${caption}; scrolls sideways` : undefined}>
        <table className="w-full text-left text-xs">
          <caption className="sr-only">{caption}</caption>
          <thead className="bg-panel text-ink2">
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>
                {hg.headers.map((h) => {
                  const s = h.column.getIsSorted();
                  return (
                    <th key={h.id} scope="col" className="px-3 py-1.5 font-medium"
                      aria-sort={s === "asc" ? "ascending" : s === "desc" ? "descending" : "none"}>
                      {h.column.getCanSort() ? (
                        <button type="button" onClick={h.column.getToggleSortingHandler()} className="tap inline-flex items-center gap-1 hover:text-ink">
                          {flexRender(h.column.columnDef.header, h.getContext())}
                          <span aria-hidden className="text-[10px]">{s === "asc" ? "▲" : s === "desc" ? "▼" : "↕"}</span>
                        </button>
                      ) : flexRender(h.column.columnDef.header, h.getContext())}
                    </th>
                  );
                })}
              </tr>
            ))}
          </thead>
          <tbody className="tabular">
            {table.getRowModel().rows.map((r) => (
              <tr key={r.id} className="border-t border-line align-top hover:bg-panel/60">
                {r.getVisibleCells().map((c) => <td key={c.id} className="px-3 py-1.5">{flexRender(c.column.columnDef.cell, c.getContext())}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && <p className="p-4 text-sm text-ink2">{empty}</p>}
      </div>
      {table.getPageCount() > 1 && (
        <nav aria-label={`${caption} pages`} className="flex items-center justify-end gap-2 border-t border-line px-3 py-1.5 text-xs">
          <button type="button" className="rounded border border-line px-2 py-0.5 disabled:opacity-40"
            onClick={() => table.previousPage()} disabled={!table.getCanPreviousPage()}>Previous</button>
          <span className="text-ink2">Page {pg.pageIndex + 1} of {table.getPageCount()}</span>
          <button type="button" className="rounded border border-line px-2 py-0.5 disabled:opacity-40"
            onClick={() => table.nextPage()} disabled={!table.getCanNextPage()}>Next</button>
        </nav>
      )}
    </div>
  );
}
