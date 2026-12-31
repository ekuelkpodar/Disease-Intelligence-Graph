// Search box (ARIA combobox) over every entity type, and the command palette (Cmd/Ctrl+K, or "/").
import { Search as SearchIcon } from "lucide-react";
import * as Dialog from "@radix-ui/react-dialog";
import { useEffect, useId, useRef, useState } from "react";
import { entityHref, go, href } from "../lib/router";
import { kindLabel, loadSearch, search, searchReady, type Hit } from "../lib/search";
import { pretty } from "../lib/style";

const EXAMPLES = ["asthma", "T2D", "APOE", "metformin", "OMIM:125853", "Seizure"];

export function SearchBox({ autoFocus = false, size = "md", onDone, placeholder, onPick, kinds, label }: {
  autoFocus?: boolean; size?: "md" | "lg"; onDone?: () => void; placeholder?: string; onPick?: (h: Hit) => void;
  kinds?: Hit["kind"][]; label?: string;
}) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[]>([]);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [ready, setReady] = useState(searchReady());
  const listId = useId();
  const seq = useRef(0);
  const hitsFor = useRef(""); // the query the visible hits belong to
  useEffect(() => {
    const n = ++seq.current;
    if (q.trim().length < 2) { setHits([]); return; }
    const t = setTimeout(() => search(q, kinds ? 40 : 12).then((h) => { if (n === seq.current) { hitsFor.current = q; setHits(kinds ? h.filter((x) => kinds.includes(x.kind)).slice(0, 12) : h); setActive(0); setReady(true); } }), 60);
    return () => clearTimeout(t);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, kinds?.join(",")]);
  const warm = () => { if (!ready) loadSearch().then(() => setReady(true)); };
  const pick = (h: Hit) => { if (onPick) onPick(h); else go(entityHref(h.id)); setQ(""); setOpen(false); onDone?.(); };
  const big = size === "lg";
  return (
    <div className="relative w-full">
      {big && <SearchIcon size={20} aria-hidden className="pointer-events-none absolute left-4 top-[1.05rem] text-ink2" />}
      <input
        role="combobox" aria-expanded={open && hits.length > 0} aria-controls={listId} aria-autocomplete="list"
        aria-activedescendant={hits[active] ? `${listId}-${active}` : undefined}
        aria-label={label ?? "Search diseases, genes, drugs, phenotypes and pathways"}
        autoFocus={autoFocus} value={q}
        placeholder={placeholder ?? "Search a disease, gene, drug, phenotype or ID (e.g. T2D, APOE, OMIM:125853)"}
        onChange={(e) => { warm(); setQ(e.target.value); setOpen(true); }}
        onFocus={() => setOpen(true)} onMouseEnter={warm} onPointerDown={warm}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(a + 1, hits.length - 1)); }
          else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
          else if (e.key === "Enter") {
            // Enter right after typing must not be lost or act on stale hits: if the list is behind the text, search now
            e.preventDefault();
            if (hitsFor.current === q && hits[active]) pick(hits[active]);
            else if (q.trim().length >= 2) {
              const asked = q;
              void search(asked, kinds ? 40 : 12).then((h) => { const f = kinds ? h.filter((x) => kinds.includes(x.kind)) : h; if (f[0] && asked === q) pick(f[0]); });
            }
          }
          else if (e.key === "Escape") setOpen(false);
        }}
        className={`w-full border border-ink2/40 bg-white outline-none transition-shadow focus:border-accent focus:ring-4 focus:ring-accent/15 ${big ? "rounded-2xl py-3.5 pl-12 pr-5 text-base shadow-[var(--shadow-lift)]" : "rounded-lg px-3 py-1.5 text-sm"}`} />
      {open && q.trim().length >= 2 && (
        <ul id={listId} role="listbox" aria-label="Search results"
          className="absolute z-40 mt-1 max-h-[60vh] w-full overflow-auto rounded-lg border border-line bg-white py-1 text-left shadow-xl">
          {!ready && <li className="px-3 py-2 text-sm text-ink2">Loading the search index…</li>}
          {ready && !hits.length && <li className="px-3 py-2 text-sm text-ink2">No match for “{q}”. Try a synonym, a gene symbol or an ID such as OMIM:125853.</li>}
          {hits.map((h, k) => (
            <li key={h.id} id={`${listId}-${k}`} role="option" aria-selected={k === active}
              onMouseDown={(e) => { e.preventDefault(); pick(h); }} onMouseEnter={() => setActive(k)}
              className={`flex cursor-pointer items-baseline gap-2 px-3 py-1.5 text-sm ${k === active ? "bg-accent/10" : ""}`}>
              <span className="w-[4.5rem] shrink-0 text-[11px] uppercase tracking-wide text-ink2">{kindLabel(h.kind)}</span>
              <span className="min-w-0">
                <span className="font-medium">{h.name}</span>
                <span className="ml-2 text-xs text-ink2">{h.kind === "disease" ? pretty(h.detail) : h.detail}
                  {h.via && h.via !== "spelling" && <> · via “{h.via}”</>}{h.via === "spelling" && <> · similar spelling</>}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function Examples() {
  return (
    <p className="mt-3 flex flex-wrap items-center gap-1.5 text-xs text-ink2"><span className="mr-0.5">Try</span>
      {EXAMPLES.map((x) => (
        <button key={x} type="button" className="btn rounded-full bg-white/80 px-2.5 py-1 text-ink" onClick={async () => {
          const [h] = await search(x, 1);
          if (h) go(entityHref(h.id));
        }}>{x}</button>
      ))}
    </p>
  );
}

export function CommandPalette() {
  const [open, setOpen] = useState(false);
  const isOpen = useRef(false); isOpen.current = open;
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName);
      if ((e.key === "k" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !typing)) { e.preventDefault(); setOpen(true); }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger ref={trigger} className="hidden items-center gap-2 rounded-full border border-line bg-panel/60 py-1.5 pl-3 pr-2 text-xs text-ink2 transition-colors hover:border-accent hover:bg-white sm:inline-flex">
        <SearchIcon size={13} aria-hidden />Search <kbd className="rounded border border-line px-1 font-sans text-[10px]">⌘K</kbd>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/30 backdrop-blur-[2px]" />
        <Dialog.Content className="fixed left-1/2 top-[12vh] z-50 w-[min(640px,94vw)] -translate-x-1/2 rounded-xl bg-white p-4 shadow-2xl"
          aria-describedby={undefined}
          // Focus goes back to the Search button on close, unless the palette was reopened in the meantime:
          // the late focus move would otherwise pull the caret out of the new search field.
          onCloseAutoFocus={(e) => { e.preventDefault(); if (!isOpen.current) trigger.current?.focus(); }}>
          <Dialog.Title className="mb-2 text-sm font-semibold">Jump to anything</Dialog.Title>
          <SearchBox autoFocus size="lg" onDone={() => setOpen(false)} />
          <div className="mt-3 flex flex-wrap gap-3 text-xs">
            {([["Home", href("home")], ["Compare", href("compare")], ["Map", href("map")], ["Hypotheses", href("hypotheses")],
              ["Methods & glossary", href("methods")]] as const).map(([l, h]) => (
              <a key={l} href={h} onClick={() => setOpen(false)} className="link">{l}</a>
            ))}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
