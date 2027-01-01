// v3 Phase 8 flows on small in-repo fixtures (e2e/fixtures/*.json), so this spec runs without the 605 MB data bundle.
// Every request under data/ is answered from a fixture or with 404; ".gz" URLs are gzipped here because the app
// decompresses them itself (load() in src/lib/data.ts). All drug, disease and score values are synthetic, except
// v3__benchmark.json, a two-split sample of the real benchmark file.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const FIXTURES = fileURLToPath(new URL("./fixtures/", import.meta.url));
const ENSEMBLE = "v3/hypotheses_ensemble.json.gz", BENCHMARK = "v3/benchmark.json.gz", NOVELTY = "v3/hypotheses_novelty.json.gz";

/** Serve data/<path> from fixtures/<path with "/" as "__", without ".gz">; `absent` paths and everything else: 404. */
async function serve(page: Page, absent: string[] = []) {
  await page.route("**/data/**", (route) => {
    const path = new URL(route.request().url()).pathname.split("/data/")[1];
    const file = FIXTURES + path.replace(/\.gz$/, "").replaceAll("/", "__");
    if (absent.includes(path) || !existsSync(file)) return route.fulfill({ status: 404, body: "not found" });
    const body = readFileSync(file);
    return path.endsWith(".gz") ? route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(body) })
      : route.fulfill({ status: 200, contentType: "application/json", body });
  });
}
const ready = (page: Page) => page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });
const cards = (page: Page) => page.getByTestId("hyp-card");
async function axe(page: Page) {
  await page.waitForTimeout(300);
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const bad = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.slice(0, 2).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
}

// Hypothesis cards are compact by default; most checks below read the details, so open them on every card.
test.beforeEach(async ({ page }) => { await page.addInitScript(() => localStorage.setItem("dig-hyp-detail", "1")); });

test("home: four question-first entry cards above the stories, evidence ladder with sources", async ({ page }) => {
  await serve(page);
  await page.goto("./");
  await ready(page);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByRole("combobox", { name: /search diseases/i })).toBeVisible();
  const want: [RegExp, string][] = [[/Understand a disease/, "#/disease/MONDO:0004979"], [/Find drug hypotheses/, "#/hypotheses"],
    [/Compare two diseases/, "#/compare?ids=MONDO:0004979,MONDO:0004975"], [/What does this gene do in disease\?/, "#/gene/ENSG00000130203"]];
  for (const [name, to] of want) await expect(page.getByRole("link", { name })).toHaveAttribute("href", to);
  await expect(page.locator("a[data-entry]")).toHaveCount(4);
  // entry cards come before "Start here"
  const order = await page.getByRole("heading", { level: 2 }).allInnerTexts();
  const start = order.indexOf("Start here"); // the section is left out when the build has no example stories
  if (start >= 0) expect(order.indexOf("What do you want to know?")).toBeLessThan(start);
  expect(order.indexOf("What do you want to know?")).toBeGreaterThanOrEqual(0);
  // ladder: counts are readable without colour (text key + aria summary), popover lists source, version, licence
  await expect(page.getByText(/What this graph is/)).toBeVisible();
  await expect(page.getByRole("img", { name: /2,000 curated, 2,500 statistical, 400 text-mined, 100 predicted edges/ })).toBeVisible();
  await page.getByRole("button", { name: "Why believe this?" }).click();
  const pop = page.getByRole("dialog", { name: "Why believe this?" });
  await expect(pop).toContainText("TEST SOURCE A");
  await expect(pop).toContainText("v0-test");
  await expect(pop).toContainText("TEST-LICENCE-1");
  await expect(pop).not.toContainText("TEST SOURCE C"); // candidate sources are not in the build
  await axe(page);
  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: /Find drug hypotheses/ }).click();
  await expect(page).toHaveURL(/#\/hypotheses$/);
});

test("disease page: evidence ladder on the genes tab lists the sources behind the listed edges", async ({ page }) => {
  await serve(page);
  await page.goto("./#/disease/MONDO:9990001?tab=genes");
  await ready(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("test disease alpha");
  await expect(page.getByRole("img", { name: /1 curated, 5 statistical, 14 text-mined, 0 predicted gene edges/ })).toBeVisible();
  await page.getByRole("button", { name: "Why believe this?" }).click();
  const pop = page.getByRole("dialog", { name: "Why believe this?" });
  await expect(pop.getByRole("row", { name: /TEST SOURCE A/ })).toContainText("TEST-LICENCE-1");
  // a source the build metadata does not describe is listed by name, with no invented version or licence
  await expect(pop.getByRole("row", { name: /unlisted_source/ })).toContainText("not recorded");
  await axe(page);
});

test("hypothesis cards v2: calibrated score, robustness, counter-evidence, path, copy as markdown", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await serve(page);
  await page.goto("./#/hypotheses");
  await ready(page);
  await expect(cards(page)).toHaveCount(4);
  await expect(page.getByText("Hypothesis, not a recommendation").first()).toBeVisible();
  // the stacker did not beat popularity in the fixture (meta.validated = false): labelled exploratory everywhere
  await expect(page.getByTestId("ensemble-note")).toContainText("Exploratory: the ensemble did not beat popularity");
  await expect(page.getByTestId("ensemble-note")).toContainText("not strictly prospective");
  // default sort = calibrated score: highest p first, the pair without an ensemble row last
  await expect(page.getByRole("combobox", { name: "Sort by" })).toHaveValue("p");
  await expect(cards(page).locator("h3")).toHaveText([/TESTDRUG-B/, /TESTDRUG-A/, /TESTDRUG-C/, /TESTDRUG-D/]);
  const b = cards(page).first();
  await expect(b).toContainText("Calibrated score (exploratory)");
  await expect(b).toContainText("31%");
  await expect(b).toContainText("rank 2 for this disease");
  await expect(b).toContainText("in the 80% set");
  await expect(b).toContainText("2/4 networks");
  await expect(b).toContainText("3/6 components agree");
  await expect(b.getByTitle(/test_component_1, test_component_2, test_component_3/)).toBeVisible();
  await expect(b.getByTestId("counter-evidence")).toContainText("2 target safety liabilities (Open Targets), e.g. test liability one, test liability two");
  await expect(b.getByTestId("counter-evidence")).toContainText("Failed or stopped trials are not shown");
  // top path = the highest-scoring one, with relation labels and the inverse edge drawn backwards
  await expect(b.getByTestId("top-path")).toContainText("score 0.42");
  await expect(b.getByTestId("top-path").getByRole("listitem")).toHaveText(["TESTDRUG-B", /—\[drug target\]→\s*TESTGENE1/, /←\[causal gene\]—\s*test disease alpha/]);
  const c = cards(page).filter({ hasText: "TESTDRUG-C" });
  await expect(c.getByTestId("counter-evidence")).toContainText("risk-raising direction");
  await expect(page.locator("body")).not.toContainText(/likely therapeutic|likely harmful/i);
  await expect(c.getByTestId("counter-evidence")).toContainText("Contraindicated for the disease or its MONDO lineage (text-mined, MeDIC): test parent disease");
  await expect(c).toContainText("in the 90% set");
  await expect(cards(page).filter({ hasText: "TESTDRUG-D" })).toContainText("not scored by the ensemble");
  // glossary tooltip on a new number
  await b.getByRole("button", { name: /What is Calibrated ensemble probability/ }).click();
  await expect(page.getByRole("dialog")).toContainText("isotonic regression");
  await page.keyboard.press("Escape");
  // copy as markdown
  await b.getByRole("button", { name: "Copy as markdown" }).click();
  await expect(b.getByRole("status")).toHaveText("Copied");
  const md = await page.evaluate(() => navigator.clipboard.readText());
  expect(md).toContain("Computational hypothesis, not medical advice.");
  for (const s of ["### TESTDRUG-B → test disease alpha", "CHEMBL9990002", "MONDO:9990001", "Proximity z with off-targets: -3.50", "(exploratory): 31%, rank 2",
    "in the 80% set", "proximal on 2 of 4 networks", "3 of 6 ensemble components", "test_component_3", "2 target safety liabilities", "Trial failures: Failed or stopped trials are not shown",
    "TESTDRUG-B —[drug target]→ TESTGENE1 ←[causal gene]— test disease alpha", "Exploratory: the ensemble did not beat popularity"]) expect(md).toContain(s);
  // sorting and the counter-evidence filter
  await page.getByRole("combobox", { name: "Sort by" }).selectOption("robust");
  await expect(cards(page).locator("h3").first()).toHaveText(/TESTDRUG-A/);
  await page.getByRole("combobox", { name: "Sort by" }).selectOption("z");
  await expect(cards(page).locator("h3")).toHaveText([/TESTDRUG-A/, /TESTDRUG-B/, /TESTDRUG-C/, /TESTDRUG-D/]);
  await page.getByRole("checkbox", { name: /hide hypotheses with counter-evidence/ }).check();
  await expect(cards(page)).toHaveCount(3);
  await expect(cards(page).filter({ hasText: "TESTDRUG-C" })).toHaveCount(0);
  await axe(page);
});

test("hypothesis cards: how novel is this? (paper percentiles of targets and disease; a description, not a score)", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await serve(page, [ENSEMBLE]);
  await page.goto("./#/hypotheses");
  await ready(page);
  await expect(page.getByTestId("novelty-note")).toContainText("In 0 of 2 hypotheses (0%) every mechanism target is more studied than the median gene");
  await expect(page.getByTestId("novelty-note")).toContainText("not a score");
  const a = cards(page).filter({ hasText: "TESTDRUG-A" });
  await expect(a.getByTestId("novelty")).toContainText("targets studied above 91% of genes (median of 3); least studied TESTGENE1, above 30%; disease studied above 97% of diseases");
  await expect(a.getByRole("link", { name: "Open TESTGENE1" })).toHaveAttribute("href", "#/gene/ENSG99910000001");
  // one target: the least-studied target is the only one, so it is not repeated; no development levels in this file
  const b = cards(page).filter({ hasText: "TESTDRUG-B" });
  await expect(b.getByTestId("novelty")).toHaveText("targets studied above 5% of genes (median of 1); 1 understudied target; disease studied above 97% of diseases");
  await expect(b.getByTestId("novelty")).not.toContainText("development level");
  // a mapping gap is shown as unknown, never as "unstudied"; a pair missing from the file has no row
  await expect(cards(page).filter({ hasText: "TESTDRUG-C" }).getByTestId("novelty")).toHaveText("targets: no paper count (not mapped); disease: no paper count (not mapped)");
  await expect(cards(page).filter({ hasText: "TESTDRUG-D" }).getByTestId("novelty")).toHaveCount(0);
  await a.getByRole("button", { name: /What is How novel is this/ }).click();
  await expect(page.getByRole("dialog")).toContainText("not a score");
  await page.keyboard.press("Escape");
  await a.getByRole("button", { name: "Copy as markdown" }).click();
  const md = await page.evaluate(() => navigator.clipboard.readText());
  expect(md).toContain("- How novel (paper counts; a description, not a score): targets studied above 91% of genes (median of 3); least studied TESTGENE1, above 30%");
  // sorting by the least-studied target puts unknowns last; it never becomes the default
  await expect(page.getByRole("combobox", { name: "Sort by" })).toHaveValue("robust");
  await page.getByRole("combobox", { name: "Sort by" }).selectOption("novel");
  await expect(cards(page).locator("h3")).toHaveText([/TESTDRUG-B/, /TESTDRUG-A/, /TESTDRUG-C/, /TESTDRUG-D/]);
  await axe(page);
});

test("hypothesis cards without the ensemble file render as before", async ({ page }) => {
  await serve(page, [ENSEMBLE, NOVELTY]);
  await page.goto("./#/hypotheses");
  await ready(page);
  await expect(cards(page)).toHaveCount(4);
  await expect(cards(page).locator("h3")).toHaveText([/TESTDRUG-A/, /TESTDRUG-B/, /TESTDRUG-C/, /TESTDRUG-D/]); // file order (z with off-targets)
  await expect(page.getByText("Hypothesis, not a recommendation").first()).toBeVisible();
  await expect(page.getByText(/^Safety:/).first()).toBeVisible();
  await expect(page.getByTestId("ensemble-note")).toHaveCount(0);
  await expect(page.getByText(/Calibrated score/)).toHaveCount(0);
  await expect(page.getByTestId("counter-evidence")).toHaveCount(0);
  await expect(page.getByTestId("novelty")).toHaveCount(0);
  await expect(page.getByTestId("novelty-note")).toHaveCount(0);
  // without the ensemble the default order is agreement across the four networks; ties keep the file order
  await expect(page.getByRole("combobox", { name: "Sort by" })).toHaveValue("robust");
  await expect(page.getByRole("combobox", { name: "Sort by" }).getByRole("option")).toHaveText(["robustness", "proximity z"]);
  // the status chip never says "untested": no record in these sources is not the same thing
  await expect(cards(page).first().getByTestId("trial-status")).toContainText("no trial record here");
  await expect(cards(page).nth(1).getByTestId("trial-status")).toContainText("in clinical trials");
  await expect(page.getByText("untested", { exact: true })).toHaveCount(0);
  await expect(cards(page).first().getByRole("button", { name: "Copy as markdown" })).toBeVisible();
  await expect(cards(page).first()).toContainText("4/4 networks"); // from hypotheses.json, independent of the ensemble
  for (const t of [/Drug repurposing/, /Gene–disease links/, /DIAMOnD candidates/]) {
    await page.getByRole("tab", { name: t }).click();
    await expect(page.getByRole("table")).toBeVisible();
  }
});

test("methods: benchmark tables with verdict pills, leaky and partial-coverage markers", async ({ page }) => {
  await serve(page);
  await page.goto("./#/methods#v3-benchmark");
  await ready(page);
  const sec = page.locator("#v3-benchmark");
  await expect(sec.getByRole("heading", { name: "Benchmark: does it beat popularity?" })).toBeVisible();
  await expect(sec.getByRole("table")).toHaveCount(2);
  for (const h of ["Scorer", "What it is", "Median AUROC (95% CI)", "Δ vs popularity (95% CI)", "Diseases won", "Verdict"])
    await expect(sec.getByRole("table").first().getByRole("columnheader", { name: h })).toBeVisible();
  const time = sec.locator("[data-split='time_split_genes']"), zero = sec.locator("[data-split='zero_shot_disease']");
  // node2vec has the best AUROC on the time split but is leaky: marked, and never shown as beating popularity
  const leaky = time.locator("tr[data-scorer='node2vec']");
  await expect(leaky).toContainText("⚠ leaky");
  await expect(leaky).toContainText("leaky: not a valid comparison");
  await expect(leaky).not.toContainText("beats popularity");
  await expect(time.getByTestId("bench-summary")).toContainText("No non-leaky scorer beats popularity on this split");
  await expect(time.getByText("✓ beats popularity")).toHaveCount(0);
  await expect(time.locator("tr[data-scorer='popularity']")).toContainText("baseline");
  await expect(time.locator("tr[data-scorer='literature']")).toContainText("✗ worse than popularity");
  await expect(time.locator("tr[data-scorer='literature']")).toContainText("−0.061 (−0.073 to −0.049)");
  await expect(time.locator("tr[data-scorer='multimodal+popularity']")).toContainText("≈ no clear difference");
  await expect(time.locator("tr[data-scorer='rwr@huri']")).toContainText("Partial coverage: ranks 44% of candidates");
  await expect(zero.locator("tr[data-scorer='expression']")).toContainText("✓ beats popularity");
  await expect(zero.locator("tr[data-scorer='expression']")).toContainText("+0.083");
  await expect(zero.locator("tr[data-scorer='node2vec']")).not.toContainText("beats popularity");
  await expect(zero.getByTestId("bench-summary")).toContainText(/\d+ of \d+ non-leaky scorers beat popularity on this split/);
  // new glossary entries are listed and reachable from the reading guide
  await expect(page.locator("#deltaPop")).toContainText("Δ vs popularity");
  await expect(page.locator("#zeroShot")).toContainText("Zero-shot split");
  await sec.getByRole("button", { name: /What is Δ vs popularity/ }).click();
  await expect(page.getByRole("dialog")).toContainText("whole 95% interval is above 0");
  await page.keyboard.press("Escape");
  await axe(page);
});

test("methods: results on new and little-studied candidates appear only when the benchmark file carries them", async ({ page }) => {
  // the fixture is a sample of the real file, which predates these fields: the columns must be absent
  await serve(page);
  await page.goto("./#/methods#v3-benchmark");
  await ready(page);
  const zero = page.locator("#v3-benchmark [data-split='zero_shot_disease']");
  await expect(zero.locator("tbody tr").first()).toBeVisible();
  await expect(zero.getByTestId("bench-beyond")).toHaveCount(0);
  await expect(zero.locator("[data-col='new']")).toHaveCount(0);
  await expect(zero.getByTestId("bench-connectivity")).toHaveCount(0);
  // synthetic values added to the same file: one scorer above chance on new drugs, one with too few diseases
  await page.route(`**/data/${BENCHMARK}`, (route) => {
    const d = JSON.parse(readFileSync(FIXTURES + "v3__benchmark.json", "utf8"));
    const s = d.splits.find((x: { key: string }) => x.key === "zero_shot_disease");
    const pick = (name: string) => s.rows.find((r: { scorer: string }) => r.scorer === name);
    pick("popularity").new = [40, 0.5, 0.5, 0.5, "not_above"];
    pick("rwr").new = [38, 0.612, 0.55, 0.66, "above"];
    pick("rwr").few = [30, 0.041, 0.01, 0.07, "ahead"];
    pick("proximity_closest").new = [35, 0.52, 0.48, 0.56, "not_above"];
    pick("proximity_closest").few = [4, 0.2, 0.1, 0.3, "too_few"];
    pick("node2vec").new = [38, 0.7, 0.65, 0.75, "above"];                 // leaky in the real file: never a win
    pick("node2vec").few = [30, 0.1, 0.05, 0.15, "ahead"];
    s.connectivity = { sets: 200, mostly: 150, fully: 20 };
    s.minAhead = 10;
    return route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(Buffer.from(JSON.stringify(d))) });
  });
  await page.reload();
  await ready(page);
  const beyond = zero.getByTestId("bench-beyond");
  await expect(beyond).toContainText("Among drugs with no known link at training time");
  await expect(beyond).toContainText("1 of the 2 non-leaky scorers that could be judged is above chance");
  await expect(beyond).toContainText("1 of the 1 non-leaky scorers that could be judged is ahead of popularity (a scorer needs at least 10 diseases to be judged)");
  await expect(beyond).toContainText("not comparable");
  await expect(zero.getByTestId("bench-connectivity")).toContainText("Of 200 evaluated disease gene sets, 150 (75%) have at least half");
  await expect(zero.locator("[data-scorer='rwr'] [data-col='new']")).toContainText("0.612 (0.550 to 0.660; 38 diseases)above chance");
  await expect(zero.locator("[data-scorer='rwr'] [data-col='few']")).toContainText("ahead");
  await expect(zero.locator("[data-scorer='proximity_closest'] [data-col='few']")).toContainText("too few diseases to say");
  await expect(zero.locator("[data-scorer='proximity_closest'] [data-col='new']")).toContainText("not above chance");
  await expect(zero.locator("[data-scorer='popularity'] [data-col='new']")).not.toContainText("chance");
  await expect(zero.locator("[data-scorer='node2vec'] [data-col='new']")).toContainText("leaky: not a valid comparison");
  await expect(zero.locator("[data-scorer='node2vec'] [data-col='new']")).not.toContainText("above chance");
  await expect(zero.locator("[data-scorer='node2vec'] [data-col='few']")).not.toContainText("ahead");
  await expect(zero.locator("[data-scorer='multimodal'] [data-col='new']")).toHaveText("not evaluable");
  // when the only little-studied result has too few diseases, the sentence says so instead of "none is ahead"
  await page.unrouteAll();
  await serve(page);
  await page.route(`**/data/${BENCHMARK}`, (route) => {
    const d = JSON.parse(readFileSync(FIXTURES + "v3__benchmark.json", "utf8"));
    const s = d.splits.find((x: { key: string }) => x.key === "zero_shot_disease");
    s.rows.find((r: { scorer: string }) => r.scorer === "rwr").few = [4, 0.2, 0.1, 0.3, "too_few"];
    s.rows.find((r: { scorer: string }) => r.scorer === "rwr").new = [3, 0.9, 0.8, 1.0, "too_few"];
    s.minAhead = 10;
    return route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(Buffer.from(JSON.stringify(d))) });
  });
  await page.reload();
  await ready(page);
  await expect(zero.getByTestId("bench-beyond")).toContainText("scores exactly 0.5, no non-leaky scorer had enough diseases to judge");
  await expect(zero.getByTestId("bench-beyond")).toContainText("(few known links at training time), no non-leaky scorer had enough diseases to judge");
  await expect(zero.locator("[data-scorer='rwr'] [data-col='new']")).toContainText("too few diseases to say");
  await expect(zero.getByTestId("bench-beyond")).not.toContainText("above chance");
  // the other split carries none of it and stays as it was
  await expect(page.locator("#v3-benchmark [data-split='time_split_genes'] [data-col='new']")).toHaveCount(0);
});

test("methods: benchmark section is hidden when the file is absent", async ({ page }) => {
  await serve(page, [BENCHMARK]);
  await page.goto("./#/methods");
  await ready(page);
  await expect(page.getByRole("heading", { name: "Methods, sources and glossary" })).toBeVisible();
  await expect(page.locator("#v3-benchmark")).toHaveCount(0);
});

for (const url of ["./", "./#/hypotheses", "./#/methods", "./#/disease/MONDO:9990001?tab=genes"]) {
  test(`@mobile v3 views use the viewport on ${url}`, async ({ page }) => {
    await serve(page);
    await page.goto(url);
    await ready(page);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(1);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });
}

test("hypothesis cards are compact by default: summary and counter-evidence show, details open per card or for all", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("dig-hyp-detail", "0"));
  await serve(page);
  await page.goto("./#/hypotheses");
  const card = page.getByTestId("hyp-card").first();
  await expect(card.getByTestId("card-summary")).toBeVisible();
  await expect(card.getByTestId("counter-evidence")).toBeVisible(); // counter-evidence is never folded away
  await expect(card.getByText(/^Safety:/)).toBeHidden();
  await card.getByText("Scores, robustness and safety record").click();
  await expect(card.getByText(/^Safety:/)).toBeVisible();
  await expect(page.getByTestId("hyp-card").nth(1).getByText(/^Safety:/)).toBeHidden();
  await page.getByRole("checkbox", { name: "show details on every card" }).check();
  await expect(page.getByTestId("hyp-card").nth(1).getByText(/^Safety:/)).toBeVisible();
});

test("hypothesis cards on a phone: the filter options fold behind one button, caveats and counter-evidence stay @mobile", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("dig-hyp-detail", "0"));
  await serve(page);
  await page.goto("./#/hypotheses");
  await expect(cards(page)).toHaveCount(4);
  const toggle = page.getByRole("button", { name: /^Filters and sort/ });
  const options = page.getByRole("group", { name: "Filters and sort" });
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(await toggle.getAttribute("aria-controls")).toBe(await page.locator("#card-filter-options").getAttribute("id"));
  await expect(options).toBeHidden();
  await expect(page.getByRole("checkbox", { name: "has a trial record" })).toBeHidden();
  // what must never be folded: the search box, the page warning, the ensemble caveat and each card's counter-evidence
  await expect(page.getByRole("searchbox", { name: "Filter cards" })).toBeVisible();
  await expect(page.getByText("Every row here is a computational hypothesis")).toBeVisible();
  await expect(page.getByTestId("ensemble-note")).toBeVisible();
  await expect(page.getByTestId("novelty-note")).toBeVisible();
  for (const c of await cards(page).all()) await expect(c.getByTestId("counter-evidence")).toBeVisible();
  const top = () => cards(page).first().evaluate((el) => el.getBoundingClientRect().top + window.scrollY); // place in the page, whatever the scroll
  const folded = await top();
  // keyboard: Enter opens, the options work, the button says how many filters are on, and closing keeps them applied
  await toggle.focus();
  await page.keyboard.press("Enter");
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await expect(options).toBeVisible();
  expect(await top()).toBeGreaterThan(folded + 100);
  await page.getByRole("checkbox", { name: "has a trial record" }).check();
  await expect(cards(page)).toHaveCount(1);
  await expect(toggle).toHaveText(/Filters and sort \(1 active\)/);
  await page.getByRole("combobox", { name: "Sort by" }).selectOption("z");
  await toggle.click();
  await expect(options).toBeHidden();
  await expect(cards(page)).toHaveCount(1);
  await expect(toggle).toHaveText(/Filters and sort \(1 active\)/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
  await axe(page);
});

test("hypothesis cards on a desktop: no fold button, every filter option is shown", async ({ page }) => {
  await serve(page);
  await page.goto("./#/hypotheses");
  await expect(cards(page)).toHaveCount(4);
  await expect(page.getByTestId("filters-toggle")).toBeHidden();
  for (const name of ["≤ 5 targets (easier to interpret)", "has a trial record", "show details on every card"]) await expect(page.getByRole("checkbox", { name })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Sort by" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Signed-path direction" })).toBeVisible();
});

test("hypothesis cards: one card per drug by default, the other diseases listed on it; a related trial record is named", async ({ page }) => {
  await serve(page, [ENSEMBLE, NOVELTY]);
  // synthetic: TESTDRUG-A against a second disease, and a trial record on a related term for TESTDRUG-C
  const full = JSON.parse(readFileSync(FIXTURES + "v2__hypotheses_full.json", "utf8"));
  full.rows.splice(1, 0, ["CHEMBL9990001", "TESTDRUG-A", "MONDO:9990002", "test disease beta", -3.0, -3.9, 3, 6, false, [0, 2, 0, 0]]);
  const hyp = JSON.parse(readFileSync(FIXTURES + "hypotheses.json", "utf8"));
  hyp.repurposing.cols.push("trialsInLineage");
  hyp.repurposing.rows.forEach((r: unknown[]) => r.push(r[0] === "CHEMBL9990003"));
  await page.route("**/data/v2/hypotheses_full.json.gz", (route) => route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(JSON.stringify(full)) }));
  await page.route("**/data/hypotheses.json.gz", (route) => route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(JSON.stringify(hyp)) }));
  await page.goto("./#/hypotheses");
  await ready(page);
  await expect(page.getByRole("checkbox", { name: "one card per drug" })).toBeChecked();
  await expect(cards(page)).toHaveCount(4);
  await expect(page.getByTestId("card-count")).toHaveText("4 drugs, 5 hypotheses");
  const a = cards(page).filter({ hasText: "TESTDRUG-A" });
  await expect(a.locator("h3")).toHaveText(/test disease alpha/);   // 4 of 4 networks: the more robust row leads
  await expect(a.getByTestId("card-others")).toContainText("Same drug, 1 more disease: test disease beta");
  await expect(cards(page).filter({ hasText: "TESTDRUG-B" }).getByTestId("card-others")).toHaveCount(0);
  await expect(cards(page).filter({ hasText: "TESTDRUG-C" }).getByTestId("trial-status")).toContainText("in trials for a related disease");
  await axe(page);
  // "Show each as a card" filters to the drug and ungroups; nothing was dropped
  await a.getByRole("button", { name: "Show each as a card" }).click();
  await expect(page.getByRole("checkbox", { name: "one card per drug" })).not.toBeChecked();
  await expect(cards(page)).toHaveCount(2);
  await expect(page.getByTestId("card-count")).toHaveText("2 hypotheses");
  await expect(cards(page).locator("h3")).toHaveText([/test disease alpha/, /test disease beta/]);
});
