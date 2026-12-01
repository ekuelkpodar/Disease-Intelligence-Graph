# UX audit: Disease Intelligence Graph web app (v1, commit fcda5cd)

Audited 2026-12-01 against the production build (`npm run build && npm run preview`). Every view was loaded at its
bare URL (`#/hub`, `#/explorer`, …), as a newcomer would land on it, at 1440×900 and 390×844 in a cold
Playwright context. Screenshots: `docs/audit/<view>-<width>.png`. Raw numbers: `docs/audit/metrics.json`.

## Summary

The app is fast, honest and well caveated, but it is organised around **analyses**, not **questions**. A
newcomer can see a lot about asthma within seconds, but answering "what is known about disease X and what could
treat it?" takes 4–6 actions across 3 views. It also needs vocabulary (LCC, s_AB, d_c, z) that only the Methods
page explains, and that only as citations. Mobile is unusable: the sidebar never collapses. Accessibility is
reasonable for a v1 (Lighthouse a11y 96–100), but axe finds serious contrast and keyboard problems that
Lighthouse misses, and every graph and heatmap interaction is mouse-only.

Top 5 problems, in priority order:
1. **No disease page.** Disease facts are split across Hub, Explorer, Modules, Tissue and Repurposing, and
   each has its own search box and selection state. Treatments for X aren't on the first screen, and
   repurposing hypotheses for X can only be found by typing X into a text filter on a separate page.
2. **Unexplained metrics.** z, FDR, LCC, d_AA, s_AB, d_c, AUROC, ARI, NMI, modularity, DrL, ForceAtlas2, UMAP,
   node2vec and "IDF-cosine" appear with no inline definition, no reference distribution and no plain-English
   reading.
3. **Mobile layout is broken** (390px): the fixed 208px nav leaves about 180px for content, and charts render as
   thumbnails (`hub-390.png`, `tissue-390.png`).
4. **Mouse-only interactions:** ego-graph tooltips, heatmap cells, hypothesis table rows, Sigma nodes and the
   lasso can't be reached by keyboard.
5. **Search only covers disease names and synonyms:** typos (`alzhiemer` → nothing), xrefs (`OMIM:125853` → nothing)
   and genes (`APOE` → matches only "Alzheimer disease 2", via a synonym) all fail.

## The 30-second test

Task: *"What is known about pulmonary arterial hypertension, and what could treat it?"*, starting from `/`.

| Step | Action | Result |
|---|---|---|
| 0 | Land on `/` | Multi-omics hub for **asthma** (default), a radial wheel of layer counts. No orientation and no "start here". |
| 1 | Type "PAH" in search, pick the first hit | Works (MONDO synonym). The wheel shows layer counts for PAH; "phenomics: no evidence" (PAH has 0 HPO annotations in this build). Drugs appear only as a bare count, "pharmacology 144". |
| 2 | Click "Open the full disease explorer →" | Ego network plus a side list. "Approved drugs (24)" is a **collapsed** `<details>`, because sections with more than 12 items start closed. |
| 3 | Expand "Approved drugs" | The answer to "what treats it" appears. |
| 4 | "What *could* treat it?": navigate to Drug repurposing | The table opens on the global top 400, not PAH. |
| 5 | Type "pulmonary arterial" in the filter | **"No pairs match."** `predictions/` holds 14 PAH hypotheses (e.g. cediranib, z = −5.47), but none is in the 400 most proximal pairs that the app ships. |

**Verdict: fail.** It takes about 5 actions over 3 views, step 4 needs the user to already know that "repurposing"
means "could treat", and the final step falsely suggests there are no hypotheses. The app ships only the 400 most
proximal of 7,315 hypotheses (`repurposing-1440.png`), so most diseases hit this dead end.

## Nielsen's 10 heuristics

Severity: 3 = major (fix in Phase 1), 2 = minor, 1 = cosmetic.

| # | Heuristic | Finding | Sev | Evidence |
|---|---|---|---|---|
| 1 | Visibility of system status | Loading states are plain "Loading disease…" text with no progress; the diseases index (3.2 MB) blocks every view for about 0.8 s, and the search box is disabled with "Loading disease index…" placeholder. Lasso/hover/selection feedback is good. | 2 | all `*-1440.png`; metrics.json `readyMs` |
| 1 | | The Hub right panel, Diseasome sidebar, Tissue sidebar and Embedding sidebar start **empty** with an instruction ("Click a layer…", "Click a disease…", "Drag on the map…"). That's correct but wastes half the screen on first view. | 2 | `hub-1440`, `diseasome-1440`, `tissue-1440`, `embedding-1440` |
| 2 | Match with the real world | Navigation labels are method names (Interactome modules, Diseasome map, Embedding space, Tissue lens), not user goals ("What treats it?", "Related diseases"). Stat labels use the papers' symbols: `d_AA`, `s_AB`, `LCC z-score (1,000 perms)`, `closest distance d_c`. | 3 | `modules-1440`, `repurposing-1440` |
| 2 | | Layer names "ionomics", "phenomics", "interactomics" are reasonable for specialists but opaque to an analyst or engineer. | 1 | `hub-1440` |
| 3 | User control and freedom | Every state is in the URL hash, so back/forward and deep links work. There's no breadcrumb, though, and changing disease in Hub doesn't carry over to Modules or Tissue (each view keeps its own `d`/`a`/`ids`). | 2 | router.ts |
| 4 | Consistency and standards | Four different disease selectors: typeahead (Hub, Explorer, Diseasome, Tissue), **native `<select>` with 1,039 alphabetical options** (Modules A/B), free-text filter (Repurposing) and category dropdown (Tissue, Embedding). Param names differ too: `d`, `a`/`b`, `focus`, `ids`. | 3 | `modules-1440`; user screenshot 08 |
| 4 | | Evidence encoding is consistent (solid/dashed/dash-dot/dotted) in Explorer and Hub, but the Repurposing path diagram reuses dashes to mean "drug→target / gene→disease hop", which isn't an evidence type. | 2 | Repurposing.tsx `PathDiagram` |
| 5 | Error prevention | The Modules picker lists only diseases with 20–500 interactome genes and doesn't say why others (type 2 diabetes, obesity disorder) are missing; the user can't learn this without reading code. The Tissue "custom" set silently drops diseases outside 20–500 genes. | 2 | Modules.tsx, TissueLens.tsx |
| 6 | Recognition rather than recall | The repurposing filter needs the user to remember exact drug/disease spellings (substring match, no suggestions). The modules table has no "your last disease" default; it always opens on asthma. | 2 | `repurposing-1440` |
| 7 | Flexibility and efficiency | No keyboard shortcuts, no command palette, no CSV export (PNG only). Expert users can deep-link, which is good. | 2 | — |
| 8 | Aesthetic and minimalist design | Ego graph: 8 colour groups × 4 dash styles × up to 130 labelled nodes at 1.5px stroke and 0.55 opacity. The dash styles are hard to tell apart at that weight, and long drug names overlap (`explorer-1440`; user screenshots 04–05 show label collisions around "BECLOMETHASONE…"). Diseasome opens as a full hairball of 7,214 nodes. | 3 | `explorer-1440`, `diseasome-1440` |
| 9 | Help users recover from errors | Errors render as "Could not load: <exception string>" with no retry and no next step. "No pairs match." gives no hint that only the top 400 are searchable. | 2 | ui.tsx `ErrorBox`; Repurposing.tsx |
| 10 | Help and documentation | All explanation lives in About/Methods, which cites papers but defines none of the metrics. There are no inline "ⓘ" definitions. The repurposing banner is the one good example of an inline plain-language caveat. | 3 | `about-1440`, `repurposing-1440` |

## Dead ends, empty states and jargon

**Views that need a selection before showing their main content:** Hub (layer panel), Diseasome (neighbour list),
Tissue lens (genes behind a cell), Embedding (lasso summary). Each needs one click; none pre-selects an
interesting example.

**Unreachable or invisible content:**
- Modules only covers the 1,039 diseases with 20–500 interactome genes. Type 2 diabetes (1,239 genes with
  L2G ≥ 0.5) and "obesity disorder" are **not available**, and the UI doesn't say why.
- Repurposing only shows the 400 most proximal of 7,315 hypotheses.
- Explorer sections with more than 12 items start collapsed. That includes genes and approved drugs for most
  common diseases, which are the most important sections.

**Jargon shown without a definition** (count of views where it appears): z / z-score (3), FDR (1), LCC (1),
d_AA (1), s_AB (2), d_c (1), AUROC (2), ARI / NMI / modularity (1), DrL / ForceAtlas2 (2), UMAP / node2vec / p=q=1 (2),
L2G (0 in UI, but used for all GWAS genes), EWAS / CpG (2), "core" (search ranking, not shown), MONDO (all).

## Performance

Production build, `vite preview` (which serves files **uncompressed**; GitHub Pages would gzip them). The
Playwright cold load was run on this Mac with no throttling.

| View | JS (decoded) | Data fetched (decoded) | First paint | Data rendered | Longest task | Data files |
|---|---|---|---|---|---|---|
| hub | 249 KB | 3.8 MB | 108 ms | 898 ms | — | diseases.json, disease/51.json |
| explorer | 248 KB | 3.8 MB | 52 ms | 832 ms | — | diseases.json, disease/51.json |
| diseasome | 412 KB | 3.5 MB | 56 ms | 1,635 ms | 199 ms | diseases.json, diseasome/genes.json, meta.json |
| modules | 421 KB | 6.6 MB | 56 ms | 828 ms | 93 ms | modules, diseases, interactome(+edges), sab.bin |
| repurposing | 245 KB | 3.2 MB | 52 ms | 832 ms | — | proximity.json, diseases.json |
| tissue | 245 KB | 4.6 MB | 52 ms | 831 ms | — | tissue(+z), modules, diseases, interactome |
| embedding | 244 KB | 3.7 MB | 56 ms | 829 ms | — | umap.json, diseases.json |
| about | 245 KB | 0.0 MB | 56 ms | 830 ms | — | meta.json |

TTI ≈ data-rendered time on every view except Diseasome and Modules, which have one long task each (DrL graph build
and ForceAtlas2). The about 830 ms floor is shared: `diseases.json` (3.2 MB raw, **687 KB gzipped**) is fetched and
parsed by every view except About, mostly to serve the search box.

**Lighthouse 12** (default mobile emulation, simulated slow 4G):

| View | Perf | A11y | Best practices | FCP | LCP | TTI |
|---|---|---|---|---|---|---|
| hub | 78 | 100 | 96 | 1.5 s | 6.1 s | 6.1 s |
| explorer | 78 | 100 | 96 | 1.4 s | 6.0 s | 6.0 s |
| repurposing | 99 | 96 | 96 | 1.4 s | 1.7 s | 1.7 s |

The gap to the Phase 1 target (≥ 85) is almost entirely the 3.2 MB index plus the 64-way disease chunk (each chunk
holds about 360 diseases, so a single disease page downloads data for 360). A small search index (names + top
synonyms, about 300 KB gzipped) plus per-disease files would clear it.

The main JS chunk is 245 KB / 79 KB gzipped (React 19 + html-to-image), and Sigma is split into its own 172 KB chunk
that loads only with the views that use it. JS isn't the bottleneck.

## Accessibility

axe-core 4.14 on each view at 1440px (Lighthouse runs only a subset of these rules, which is why it reports 96–100):

| Rule | Impact | Views | Detail |
|---|---|---|---|
| color-contrast | serious | hub, explorer, diseasome, modules, repurposing | Accent `#257de0` on white is **4.12:1** (needs 4.5:1 for text under 18px); white on accent buttons is the same 4.12:1. A darker accent such as `#1b64be` (in the existing SEQ ramp) passes. |
| link-in-text-block | serious | hub, modules | Inline links differ from surrounding `#666` text only by colour (1.39:1 between the two). |
| label-content-name-mismatch | serious | hub | Wheel links have `aria-label="genomics: 10199"` while the visible text is "10,199". |
| nested-interactive | serious | hub | Focusable `<a>` inside an `<svg role="img">`. |
| scrollable-region-focusable | serious | repurposing, about | The hypotheses table's scroll container and `<main>` aren't keyboard-scrollable. |
| page-has-heading-one | moderate | 7 of 8 views | Only About has an `<h1>`. Panel titles are `<h2>`. |

**Keyboard (25 Tab presses per view):** nav links and buttons get the browser's default focus ring. The search input
removes its outline (`outline-none`) and only changes border colour, which is too weak a focus indicator. These
can't be operated by keyboard at all:
- ego-graph nodes, which are hover-only, so their source and score tooltips are mouse-only
- tissue heatmap cells (`<rect onClick>`)
- hypothesis rows (`<tr onClick>`)
- Sigma nodes
- the UMAP lasso

**Colour-only encodings:**
- Ego graph: the 8 relation groups use colour only. Node shape is always a circle, although each node also sits
  in its own angular sector, which helps.
- Modules: "A only / B only / shared / DIAMOnD" use colour only (blue/orange/green/yellow). Blue vs orange is safe,
  but green vs yellow is weak under deuteranopia.
- Evidence type: encoded by dash pattern, so not colour-only. At 1.5px and 55% opacity the four patterns are hard
  to tell apart in practice, and the legend line is 2px. Phase 1 should use shape on the node as well
  (● curated, ◆ statistical, ▲ text-mined, ○ predicted) or a thicker stroke.
- Tissue lens: a diverging blue–grey–red scale with a numeric legend works under the common colour-vision
  deficiencies.

**Screen readers:** Sigma canvases and the UMAP canvas have no text alternative beyond a single `aria-label`. None
of the charts has a tabular fallback.

## Mobile (390px)

Every view fails (`*-390.png`). The fixed `w-52` nav stays visible and `<main>` gets about 180px. Charts shrink to
unreadable thumbnails, and stat tiles wrap one word per line. The audit's document-overflow check didn't catch this
because `<main>` scrolls internally, so Phase 1's Playwright tests need a "content width ≥ 340px" assertion, not a
document-overflow check.

## What already works (keep it)

- Every state is in the URL. Deep links and back/forward work.
- Export PNG on every panel, and the research-tool disclaimer is in every exported image.
- Lazy chunks per view. No console errors on any view.
- Evidence types are kept visually distinct, and the copy around predictions is careful ("hypothesis, not a
  recommendation").
- Number-provenance discipline: the UI reads every number from `meta.json` / data files, and none is hard-coded
  (verified by reading every view).
