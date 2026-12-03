// Shared table columns for compact edge rows [id, name, predicate, evidence, score, sources, detail].
import type { ColumnDef } from "@tanstack/react-table";
import * as Tabs from "@radix-ui/react-tabs";
import type { ReactNode } from "react";
import type { Row } from "../lib/data";
import { entityHref, setParams } from "../lib/router";
import { predLabel } from "../lib/style";
import type { CsvSpec } from "./DataTable";
import { Metric } from "./Metric";
import { EvidenceBadge } from "./ui";

const EV_ORDER: Record<string, number> = { curated: 0, statistical: 1, text_mined: 2, predicted: 3 };

export function rowColumns(opts: { nameHeader?: string; scoreKey?: (r: Row) => string | undefined; relation?: boolean } = {}): ColumnDef<Row, unknown>[] {
  const cols: ColumnDef<Row, unknown>[] = [
    { id: "name", header: opts.nameHeader ?? "Name", accessorFn: (r) => r[1],
      cell: (c) => <a className="link font-medium" href={entityHref(c.row.original[0])}>{c.row.original[1]}</a> },
  ];
  if (opts.relation !== false) cols.push({ id: "rel", header: "Relation", accessorFn: (r) => predLabel(r[2]) });
  cols.push(
    { id: "ev", header: "Evidence", accessorFn: (r) => r[3], sortingFn: (a, b) => EV_ORDER[a.original[3]] - EV_ORDER[b.original[3]],
      cell: (c) => <EvidenceBadge ev={c.row.original[3]} /> },
    { id: "score", header: "Score", accessorFn: (r) => r[4] ?? -1,
      cell: (c) => {
        const r = c.row.original;
        if (r[4] === null) return <span className="text-ink2">—</span>;
        const k = opts.scoreKey?.(r);
        return k ? <Metric k={k} value={r[4]}>{r[4].toFixed(2)}</Metric> : r[4].toFixed(2);
      } },
    { id: "src", header: "Sources", accessorFn: (r) => r[5].join(", "),
      cell: (c) => <span className="text-ink2" title={c.row.original[5].join(", ")}>{c.row.original[5].length > 2 ? `${c.row.original[5].slice(0, 2).join(", ")} +${c.row.original[5].length - 2}` : c.row.original[5].join(", ")}</span> },
    { id: "detail", header: "Detail", accessorFn: (r) => r[6] ?? "", cell: (c) => <span className="text-ink2">{c.row.original[6] ?? ""}</span> },
  );
  return cols;
}

export const rowCsv = (name: string): CsvSpec<Row> => ({
  name, header: ["id", "name", "relation", "evidence", "score", "sources", "detail"],
  row: (r) => [r[0], r[1], r[2], r[3], r[4], r[5], r[6]],
});

/** Scores that have a glossary entry. */
export const scoreKeyOf = (r: Row) => (r[2] === "GWAS_LOCUS" ? "l2g" : r[2] === "INTERACTS_WITH" ? "string" : undefined);

/** URL-driven tabs (?tab=...) built on Radix Tabs, horizontally scrollable on small screens. */
export function PageTabs({ tabs, value }: { tabs: { key: string; label: ReactNode; content: () => ReactNode; hidden?: boolean }[]; value: string }) {
  const visible = tabs.filter((t) => !t.hidden);
  const cur = visible.some((t) => t.key === value) ? value : visible[0].key;
  return (
    <Tabs.Root value={cur} onValueChange={(v) => setParams({ tab: v === visible[0].key ? null : v }, false)}>
      <Tabs.List aria-label="Sections" className="sticky top-[var(--header-h)] z-20 -mx-4 flex gap-0.5 overflow-x-auto border-b border-line bg-white/90 px-4 backdrop-blur-md sm:-mx-5 sm:px-5">
        {visible.map((t) => (
          <Tabs.Trigger key={t.key} value={t.key}
            className="-mb-px shrink-0 rounded-t-md border-b-2 border-transparent px-3 py-2.5 text-sm text-ink2 transition-colors hover:bg-panel hover:text-ink data-[state=active]:border-accent data-[state=active]:font-medium data-[state=active]:text-ink">
            {t.label}
          </Tabs.Trigger>
        ))}
      </Tabs.List>
      {visible.map((t) => (
        <Tabs.Content key={t.key} value={t.key} className="pt-4 outline-none">{t.key === cur && t.content()}</Tabs.Content>
      ))}
    </Tabs.Root>
  );
}
