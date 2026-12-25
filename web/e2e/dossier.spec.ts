// Evidence drawer (#/evidence) and hypothesis dossier (#/hypotheses?dossier=) on the in-repo fixtures
// (e2e/fixtures/v3__evidence.json and v3__hypotheses_dossier.json, written by Python and synthetic). Every request
// under data/ is answered from a fixture or with 404, so this runs without the data bundle. It shows that the
// views print what the files hold; it says nothing about real data.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const FIXTURES = fileURLToPath(new URL("./fixtures/", import.meta.url));
const EVIDENCE = "v3/evidence.json.gz", DOSSIER = "v3/hypotheses_dossier.json.gz", NOVELTY = "v3/hypotheses_novelty.json.gz";
const CLAIMS: { title: string; claim: { id: string } }[] = JSON.parse(readFileSync(FIXTURES + "v3__evidence.json", "utf8")).claims;
const claimId = (title: string) => CLAIMS.find((c) => c.title === title)!.claim.id;
// tokens of the withheld records in tests/fixtures/provenance_cases.json, and names of local-only sources
const MUST_NOT_APPEAR = ["SYNTHETIC-LOCAL", "99990014", "CTD", "FinnGen", "HMDB", "FooDB", "ClinicalTrials", "OmniPath", "CollecTRI"];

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
/** Uncaught errors and every request made. 404s for data files are expected here. */
function watch(page: Page) {
  const errors: string[] = [], requests: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error" && !/404|Failed to load resource/.test(m.text())) errors.push(m.text()); });
  page.on("request", (q) => requests.push(q.url()));
  return { errors, external: () => { const o = new URL(page.url()).origin; return requests.filter((u) => !u.startsWith(o + "/") && !/^(data:|blob:)/.test(u)); } };
}
const ready = (page: Page) => page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });
const overflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
async function axe(page: Page) {
  await page.waitForTimeout(300);
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const bad = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.slice(0, 2).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
}

// ---------------------------------------------------------------------------------------------------- evidence drawer
const drawer = (page: Page) => page.getByTestId("evidence-drawer");
async function openClaim(page: Page, title: string): Promise<Locator> {
  await serve(page);
  await page.goto("/#/evidence");
  await ready(page);
  await page.getByRole("button", { name: `Open evidence: ${title}` }).click();
  await expect(drawer(page)).toBeVisible();
  return drawer(page);
}

test("evidence page lists the claims with their count sentence and badges, under a synthetic banner", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await page.goto("/#/evidence");
  await ready(page);
  await expect(page).toHaveTitle(/Evidence records/);
  await expect(page.getByRole("heading", { level: 1, name: "Evidence records" })).toBeVisible();
  await expect(page.getByTestId("synthetic-banner")).toContainText("Synthetic demonstration data");
  await expect(page.getByTestId("claim-card")).toHaveCount(CLAIMS.length);
  const five = page.getByTestId("claim-card").filter({ hasText: "five records two studies one unknown" });
  await expect(five.getByTestId("claim-text")).toHaveText("5 records, 2 independent studies, 1 of unknown basis");
  await expect(page.getByTestId("claim-card").filter({ hasText: "retraction" }).getByTestId("claim-badges")).toContainText("3 records retracted or withdrawn");
  await expect(page.getByTestId("claim-card").filter({ hasText: "disagree same population" }).getByTestId("claim-badges")).toContainText("contradiction in the same context");
  await axe(page);
  expect(w.errors).toEqual([]);
  expect(w.external()).toEqual([]);
});

test("two databases relaying one study: 2 records, 1 independent study, marked as a repeated citation", async ({ page }) => {
  const d = await openClaim(page, "two aggregators one study");
  await expect(d).toHaveAttribute("role", "dialog");
  await expect(d).toHaveAttribute("aria-modal", "true");
  await expect(d.getByTestId("count-sentence")).toHaveText("2 records from 1 independent study; 1 repeats a study already counted.");
  await expect(d.getByTestId("unknown-sentence")).toHaveText("0 of unknown basis (no identifier, so they cannot be counted as independent).");
  await expect(d.getByTestId("study-group")).toHaveCount(1);
  await expect(d.getByTestId("study-group")).toContainText("repeated citation");
  await expect(d.getByTestId("study-group")).toContainText("2 databases: Synthetic DB A, Synthetic DB B");
  await expect(d.getByTestId("ev-claim")).toContainText(claimId("two aggregators one study"));
  await expect(d.getByTestId("ev-claim")).toContainText("MONDO:9990001");
  // both records carry an https link: rendered, and never without noopener noreferrer
  await expect(d.getByRole("link", { name: "source record" })).toHaveCount(2);
  for (const a of await d.locator("a[href^='http']").all()) await expect(a).toHaveAttribute("rel", "noopener noreferrer");
});

test("five records are two studies and one of unknown basis; evidence types are four separate cells", async ({ page }) => {
  const d = await openClaim(page, "five records two studies one unknown");
  await expect(d.getByTestId("count-sentence")).toHaveText("5 records from 2 independent studies; 2 repeat a study already counted.");
  await expect(d.getByTestId("unknown-sentence")).toHaveText("1 of unknown basis (no identifier, so it cannot be counted as independent).");
  const cells = d.getByTestId("ev-types").locator("li[data-type]");
  await expect(cells).toHaveCount(4);
  await expect(d.locator("li[data-type='curated']")).toContainText(/curated\s*2\s*records; 1 independent study; 0 of unknown basis/);
  await expect(d.locator("li[data-type='statistical']")).toContainText(/statistical\s*2\s*records; 1 independent study; 1 of unknown basis/);
  await expect(d.locator("li[data-type='text_mined']")).toContainText(/text-mined\s*1\s*record; 1 independent study/);
  await expect(d.locator("li[data-type='predicted']")).toContainText(/predicted\s*0\s*records/);
  await expect(d.getByTestId("ev-types")).toContainText("not added up");
  await expect(d.getByTestId("study-group").filter({ hasText: "unknown basis" })).toContainText("unknown (the record gives no publication or study identifier)");
  // an unavailable value is the word "unknown", never an empty cell
  const texts = await d.getByTestId("evidence-records").locator("tbody td").allInnerTexts();
  expect(texts.length).toBeGreaterThan(0);
  expect(texts.filter((t) => t.trim() === "" || t.trim() === "–" || t.trim() === "-")).toEqual([]);
});

test("disagreements show both sides with their context, and the label says what kind it is", async ({ page }) => {
  let d = await openClaim(page, "disagree different populations");
  const c = d.getByTestId("conflict");
  await expect(c).toHaveCount(1);
  await expect(c.getByTestId("conflict-label")).toHaveText("different contexts (not necessarily a contradiction)");
  const pop = c.locator("tr[data-field='population']");
  await expect(pop.locator("[data-side='a']")).toHaveText("synthetic population Y");
  await expect(pop.locator("[data-side='b']")).toHaveText("synthetic population X");
  await expect(pop).toContainText("differs");
  await expect(c.locator("tr[data-field='direction'] [data-side='a']")).toHaveText("decrease");
  await expect(c.locator("tr[data-field='direction'] [data-side='b']")).toHaveText("increase");
  const a = (await pop.locator("[data-side='a']").boundingBox())!, b = (await pop.locator("[data-side='b']").boundingBox())!;
  expect(Math.abs(a.y - b.y)).toBeLessThan(2); // side by side: same row, one beside the other
  expect(a.x + a.width).toBeLessThanOrEqual(b.x + 1);
  await expect(d).not.toContainText("contradiction in the same context");

  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Open evidence: disagree same population" }).click();
  d = drawer(page);
  await expect(d.getByTestId("conflict-label")).toHaveText("contradiction in the same context");
  await expect(d.locator("tr[data-field='population'] [data-side='a']")).toHaveText("synthetic population X");
  await expect(d.locator("tr[data-field='population'] [data-side='b']")).toHaveText("synthetic population X");

  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Open evidence: disagree context unknown" }).click();
  await expect(drawer(page).getByTestId("conflict-label")).toHaveText("context unknown: cannot tell");
  await expect(drawer(page).locator("tr[data-field='population'] [data-side='a']")).toHaveText("unknown");
});

test("retracted and withdrawn records are shown, out of the support count, with the reason", async ({ page }) => {
  const d = await openClaim(page, "retraction");
  await expect(d.getByTestId("count-sentence")).toHaveText("1 record from 1 independent study; 0 repeat a study already counted.");
  await expect(d.getByTestId("ev-counts")).toContainText("4 records are listed below; 1 counts as support.");
  await expect(d.getByTestId("study-group")).toHaveCount(3);
  const ret = d.locator("[data-testid='study-group'][data-status='retracted']");
  await expect(ret).toContainText("retracted: not counted as support");
  await expect(ret).toContainText("PMID:99990006");
  await expect(ret).toContainText("0 counted as support");
  await expect(ret.getByTestId("retracted-reasons")).toContainText("Record A-6 from Synthetic DB A: marked retracted.");
  await expect(ret.getByTestId("retracted-reasons")).toContainText("Record B-6 from Synthetic DB B: relays a study that another record marks as retracted");
  expect(await ret.locator("dl").evaluate((el) => getComputedStyle(el).textDecorationLine)).toContain("line-through");
  await expect(d.locator("[data-testid='study-group'][data-status='withdrawn']")).toContainText("withdrawn: not counted as support");
  const row = d.getByTestId("evidence-records").locator("tr[data-record='A-6']");
  await expect(row).toContainText("not counted as support");
  await expect(row).toContainText("retracted");
});

test("ambiguous mapping and missing links: counts shown, no link invented", async ({ page }) => {
  const d = await openClaim(page, "ambiguous mapping and missing url");
  await expect(d.getByTestId("ev-mapping")).toContainText("1 record with an ambiguous mapping");
  await expect(d.getByTestId("ev-mapping")).toContainText("1 record whose mapping is unknown");
  await expect(d.getByTestId("ev-links")).toContainText("2 records: no link available.");
  const links = d.getByTestId("record-link");
  await expect(links).toHaveCount(3);
  await expect(links.filter({ hasText: "no link available" })).toHaveCount(2);
  await expect(links.filter({ hasText: "no link available" }).locator("a")).toHaveCount(0);
  await expect(d.locator("a[href]")).toHaveCount(1);
  await expect(d.locator("a[href]")).toHaveAttribute("href", "https://example.org/a/10");
  await expect(d.locator("a[href]")).toHaveAttribute("rel", "noopener noreferrer");
  await expect(d.getByTestId("evidence-records").locator("tr[data-record='A-10']")).toContainText("(ambiguous)");
});

test("local-only records are a withheld count and nothing else", async ({ page }) => {
  const d = await openClaim(page, "local only");
  await expect(d.getByTestId("ev-withheld")).toContainText("2 records from local-only sources withheld.");
  await expect(d.getByTestId("ev-withheld")).toContainText("not shown in this public view");
  await expect(d.getByTestId("count-sentence")).toHaveText("1 record from 1 independent study; 0 repeat a study already counted.");
  await expect(d.getByTestId("evidence-records").locator("tbody tr")).toHaveCount(1);
  const text = await page.locator("body").innerText(), html = await page.content();
  for (const t of MUST_NOT_APPEAR) { expect(text, t).not.toContain(t); expect(html, t).not.toContain(t); }
});

test("drawer by keyboard: Enter opens, focus moves in and stays in, Escape closes, focus returns", async ({ page }) => {
  await serve(page);
  await page.goto("/#/evidence");
  await ready(page);
  const opener = page.getByRole("button", { name: "Open evidence: two aggregators one study" });
  await opener.focus();
  await page.keyboard.press("Enter");
  const d = page.getByRole("dialog", { name: "two aggregators one study" });
  await expect(d).toBeVisible();
  await expect(page).toHaveURL(/#\/evidence\?claim=claim:/);
  expect(await page.evaluate(() => !!document.activeElement?.closest("[role='dialog']"))).toBe(true);
  for (let i = 0; i < 12; i++) {
    await page.keyboard.press("Tab");
    expect(await page.evaluate(() => !!document.activeElement?.closest("[role='dialog']"))).toBe(true);
  }
  await page.keyboard.press("Shift+Tab");
  expect(await page.evaluate(() => !!document.activeElement?.closest("[role='dialog']"))).toBe(true);
  // the records table scrolls sideways in a labelled region that the keyboard can reach
  await expect(d.getByRole("group", { name: /All listed evidence records/ })).toHaveAttribute("tabindex", "0");
  await page.keyboard.press("Escape");
  await expect(d).toHaveCount(0);
  await expect(opener).toBeFocused();
  await expect(page).not.toHaveURL(/claim=/);
  // Back reopens what Escape closed, and Back again closes it: the open claim is history, not hidden state
  await page.goBack();
  await expect(d).toBeVisible();
  await page.goBack();
  await expect(d).toHaveCount(0);
});

test("a link with ?claim= opens that claim after a reload; an unknown id gets a message", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await page.goto(`/#/evidence?claim=${claimId("retraction")}`);
  await page.reload();
  await ready(page);
  await expect(page.getByRole("dialog", { name: "retraction" })).toBeVisible();
  await expect(drawer(page).getByTestId("synthetic-banner")).toBeVisible();
  await axe(page);
  await page.getByRole("button", { name: "Close" }).click();
  await expect(drawer(page)).toHaveCount(0);
  await page.goto("/#/evidence?claim=claim:doesnotexist");
  await expect(page.getByTestId("no-claim")).toContainText("No claim with the id claim:doesnotexist is in this build.");
  await expect(drawer(page)).toHaveCount(0);
  expect(w.errors).toEqual([]);
  expect(w.external()).toEqual([]);
});

test("a build without the evidence file says so plainly", async ({ page }) => {
  const w = watch(page);
  await serve(page, [EVIDENCE]);
  await page.goto(`/#/evidence?claim=${claimId("retraction")}`);
  await ready(page);
  const msg = page.getByTestId("no-evidence");
  await expect(msg).toHaveAttribute("role", "status");
  await expect(msg).toContainText("This build has no claim-level evidence records.");
  await expect(msg).toContainText("assembled graph");
  await expect(page.getByTestId("claim-card")).toHaveCount(0);
  await expect(page.locator("[role='status'] .animate-spin")).toHaveCount(0);
  await expect(drawer(page)).toHaveCount(0);
  expect(w.errors).toEqual([]);
});

test("Tools links to the evidence page", async ({ page }) => {
  await serve(page);
  await page.goto("/#/tools");
  await ready(page);
  await page.getByRole("link", { name: /Evidence records/ }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Evidence records" })).toBeVisible();
});

// ---------------------------------------------------------------------------------------------------- hypothesis dossier
const A = "CHEMBL9990001|MONDO:9990001", B = "CHEMBL9990002|MONDO:9990001", C = "CHEMBL9990003|MONDO:9990002";
const dossier = (page: Page) => page.getByTestId("dossier");
async function openDossier(page: Page, key: string, absent: string[] = []): Promise<Locator> {
  await serve(page, absent);
  await page.goto(`/#/hypotheses?dossier=${encodeURIComponent(key)}`);
  await ready(page);
  await expect(dossier(page)).toBeVisible();
  await expect(dossier(page).getByRole("status").filter({ hasText: "Loading" })).toHaveCount(0);
  return dossier(page);
}

test("dossier opens from the card's button, in the fixed order of sections, and closes back to the button", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await page.goto("/#/hypotheses");
  await ready(page);
  const card = page.getByTestId("hyp-card").filter({ hasText: "TESTDRUG-A" });
  const button = card.getByRole("button", { name: /^Dossier/ });
  await expect(button).toHaveClass(/\btap\b/);
  await button.focus();
  await page.keyboard.press("Enter");
  const d = page.getByRole("dialog", { name: "TESTDRUG-A → test disease alpha" });
  await expect(d).toBeVisible();
  await expect(page).toHaveURL(/dossier=CHEMBL9990001%7CMONDO:9990001/);
  await expect(d.getByTestId("dossier-label")).toHaveText("Hypothesis, not a recommendation");
  await expect(d.getByTestId("synthetic-banner")).toBeVisible();
  await expect(d.getByTestId("dossier-method")).toContainText("Guney 2016 network proximity");
  expect(await d.getByRole("heading", { level: 3 }).allInnerTexts()).toEqual(["Method", "Assumptions", "Evidence for", "Evidence against",
    "Prior attention", "Networks", "Trials", "Limitations", "Sets", "Change history"]);
  await expect(d.getByTestId("dossier-assumptions").locator("li")).toHaveCount(5);
  // evidence for: values from the file, unknown printed as the word
  await expect(d.locator("[data-testid='dossier-for'] [data-kind='network_proximity_z']")).toContainText("-3.1");
  await expect(d.locator("[data-testid='dossier-for'] [data-kind='calibrated_score'] dd")).toContainText(/^unknown/);
  await expect(d.locator("[data-testid='dossier-for'] [data-kind='in_trials'] dd")).toContainText(/^no/);
  // prior attention points at the card and repeats no number
  await expect(d.getByTestId("dossier-attention")).toContainText("“How novel?” row");
  await expect(d.getByTestId("dossier-attention")).toContainText("Few papers is not proof of novelty.");
  expect(await d.getByTestId("dossier-attention").innerText()).not.toMatch(/\d/);
  await expect(d.getByTestId("dossier-history")).toContainText("No change history is recorded for this build.");
  await expect(d.getByTestId("dossier-sets")).toContainText("This hypothesis is read from the networks set.");
  await expect(d.getByTestId("dossier-sets")).toContainText("The networks set holds 2 hypotheses and the full-targets set holds 2. 1 is in both");
  await expect(d.getByTestId("dossier-sets")).toContainText("Counts from one are not shares of the other.");
  await axe(page);
  await page.keyboard.press("Escape");
  await expect(d).toHaveCount(0);
  await expect(button).toBeFocused();
  await expect(page).not.toHaveURL(/dossier=/);
  await expect(page.getByTestId("hyp-card")).toHaveCount(4);
  expect(w.errors).toEqual([]);
  expect(w.external()).toEqual([]);
});

test("network sentence names the networks that could test the hypothesis, never a share of all four", async ({ page }) => {
  let d = await openDossier(page, A);
  await expect(d.getByTestId("network-sentence")).toHaveText("Supported on 2 of the 2 networks that could test it; 2 networks could not test it.");
  await expect(d.locator("tr[data-net='string']")).toContainText("assessed, z = -3.1");
  await expect(d.locator("tr[data-net='huri']")).toContainText("could not test this hypothesis");
  await expect(d.getByTestId("dossier-networks")).not.toContainText("of 4");
  await expect(d.getByTestId("dossier-networks")).not.toContainText("of the 4");
  await page.keyboard.press("Escape");

  await page.goto(`/#/hypotheses?dossier=${encodeURIComponent(B)}`);
  d = dossier(page);
  await expect(d.getByTestId("network-sentence")).toHaveText("Supported on 2 of the 4 networks that could test it.");
  await expect(d.getByTestId("dossier-networks")).not.toContainText("could not test it;");
  await expect(d.locator("tr[data-status='assessed']")).toHaveCount(4);
  await page.keyboard.press("Escape");

  await page.goto(`/#/hypotheses?dossier=${encodeURIComponent(C)}`);
  d = dossier(page);
  await expect(d.getByTestId("network-sentence")).toHaveText("Not run on the four networks (this hypothesis is only in the full-targets set).");
  await expect(d.locator("tr[data-status='unknown']")).toHaveCount(4);
  await expect(d.locator("tr[data-net='consensus']")).toContainText("not run");
  await expect(d.getByTestId("dossier-sets")).toContainText("This hypothesis is read from the full-targets set.");
});

test("trials: the same fixed note for every hypothesis, never a count or a trial id", async ({ page }) => {
  let d = await openDossier(page, A);
  const first = await d.getByTestId("dossier-trials").innerText();
  expect(first).toContain("A failed trial does not establish general ineffectiveness.");
  expect(first).toContain("Trial records are local-only data and are not shown in this view.");
  expect(first).not.toMatch(/\d/);
  expect(await page.locator("body").innerText()).not.toContain("NCT");
  await page.keyboard.press("Escape");
  await page.goto(`/#/hypotheses?dossier=${encodeURIComponent(B)}`);
  d = dossier(page);
  await expect(d.getByTestId("network-sentence")).toBeVisible();
  expect(await d.getByTestId("dossier-trials").innerText()).toBe(first);
  expect(await page.locator("body").innerText()).not.toContain("NCT");
  expect(await page.content()).not.toContain("NCT0");
});

test("counter-evidence: status in words, and 'not assessed' is not read as none", async ({ page }) => {
  let d = await openDossier(page, A);
  const against = d.getByTestId("dossier-against");
  await expect(against.locator("[data-kind]")).toHaveCount(4);
  await expect(against.locator("[data-kind='contraindication']").getByTestId("against-status")).toHaveText("none found");
  await expect(against.locator("[data-kind='harmful_direction']").getByTestId("against-status")).toHaveText("not assessed");
  await expect(against.locator("[data-kind='harmful_direction']")).toContainText("direction unknown");
  await expect(against.locator("[data-kind='failed_trials']").getByTestId("against-status")).toHaveText("not assessed");
  await expect(against.locator("[data-kind='failed_trials']")).toContainText("trial records are local-only data");
  await expect(d.getByTestId("dossier-counter")).toHaveText("In all: 0 found, 1 none found, 3 not assessed.");
  await expect(against).toContainText("“Not assessed” is not an absence of counter-evidence");
  // the status chips never use the file's code word; the notes are the file's own sentences and are printed as written
  expect((await against.getByTestId("against-status").allInnerTexts()).join(" ")).not.toContain("unassessed");
  await page.keyboard.press("Escape");
  await page.goto(`/#/hypotheses?dossier=${encodeURIComponent(B)}`);
  d = dossier(page);
  await expect(d.locator("[data-testid='dossier-against'] [data-kind='contraindication']").getByTestId("against-status")).toHaveText("found");
  await expect(d.locator("[data-testid='dossier-against'] [data-kind='harmful_direction']")).toContainText("likely harmful");
  await expect(d.getByTestId("dossier-counter")).toHaveText("In all: 2 found, 0 none found, 2 not assessed.");
});

test("a link with ?dossier= opens the dossier after a reload and keeps the other parameters", async ({ page }) => {
  await serve(page);
  await page.goto(`/#/hypotheses?tab=repurposing&q=TESTDRUG&dossier=${encodeURIComponent(B)}`);
  await page.reload();
  await ready(page);
  const d = page.getByRole("dialog", { name: "TESTDRUG-B → test disease alpha" });
  await expect(d).toBeVisible();
  await expect(d.getByTestId("network-sentence")).toHaveText("Supported on 2 of the 4 networks that could test it.");
  await d.getByRole("button", { name: "Close" }).click();
  await expect(d).toHaveCount(0);
  await expect(page).toHaveURL(/tab=repurposing/);
  await expect(page).toHaveURL(/q=TESTDRUG/);
  await expect(page).not.toHaveURL(/dossier=/);
  await expect(page.getByRole("tab", { name: /Drug repurposing/ })).toHaveAttribute("aria-selected", "true");
});

test("no dossier file, or no row for the hypothesis: a short message and the cards keep working", async ({ page }) => {
  const w = watch(page);
  let d = await openDossier(page, A, [DOSSIER]);
  await expect(d.getByTestId("dossier-status")).toContainText("This build has no dossier file");
  await expect(d.getByTestId("dossier-status")).toHaveAttribute("role", "status");
  await expect(d.getByTestId("dossier-label")).toHaveText("Hypothesis, not a recommendation");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("hyp-card")).toHaveCount(4);
  await expect(page.getByTestId("hyp-card").first().getByRole("button", { name: /^Dossier/ })).toBeVisible();
  expect(w.errors).toEqual([]);

  await page.unroute("**/data/**");
  await page.goto("about:blank"); // a new document, so the files are fetched again
  d = await openDossier(page, "CHEMBL9990004|MONDO:9990002", [NOVELTY]);
  await expect(d.getByTestId("dossier-status")).toHaveText("No dossier for this hypothesis in this build.");
  await page.keyboard.press("Escape");
  // without the novelty file, prior attention says it is not available
  await page.unroute("**/data/**");
  await page.goto("about:blank"); // a new document, so the files are fetched again
  d = await openDossier(page, A, [NOVELTY]);
  await expect(d.getByTestId("dossier-attention")).toContainText("Prior attention is not available in this build.");
  await expect(d.getByTestId("dossier-attention")).toContainText("Few papers is not proof of novelty.");
});

// ---------------------------------------------------------------------------------------------------- phones
for (const width of [320, 390]) {
  test(`@mobile evidence drawer and dossier fit a ${width} px screen`, async ({ page }) => {
    const w = watch(page);
    await page.setViewportSize({ width, height: 700 });
    await serve(page);
    await page.goto("/#/evidence");
    await ready(page);
    expect(await overflow(page)).toBeLessThanOrEqual(0);
    await page.getByRole("button", { name: "Open evidence: disagree different populations" }).click();
    const d = drawer(page);
    await expect(d).toBeVisible();
    const box = (await d.boundingBox())!;
    expect(Math.round(box.x)).toBe(0);
    expect(Math.round(box.width)).toBe(width); // full width on a phone
    expect(await overflow(page)).toBeLessThanOrEqual(0);
    expect(await d.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
    await expect(d.getByRole("group", { name: /All listed evidence records/ })).toBeVisible();
    await axe(page);
    await d.getByRole("button", { name: "Close" }).click();
    await expect(d).toHaveCount(0);

    await page.goto("/#/hypotheses");
    await ready(page);
    await expect(page.getByTestId("hyp-card").first()).toBeVisible();
    expect(await overflow(page)).toBeLessThanOrEqual(0);
    await page.getByTestId("hyp-card").filter({ hasText: "TESTDRUG-A" }).getByRole("button", { name: /^Dossier/ }).click();
    const h = dossier(page);
    await expect(h.getByTestId("network-sentence")).toBeVisible();
    expect(Math.round((await h.boundingBox())!.width)).toBe(width);
    expect(await overflow(page)).toBeLessThanOrEqual(0);
    expect(await h.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
    await axe(page);
    expect(w.errors).toEqual([]);
    expect(w.external()).toEqual([]);
  });
}

// ------------------------------------------------------------------ evidence records on entity pages
test("disease page: the claims that name the disease are listed and one opens in the drawer, with the claim in the URL", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await page.goto("./#/disease/MONDO:9990001");
  await ready(page);
  const panel = page.getByTestId("entity-claims");
  await expect(panel.getByRole("heading", { level: 2 })).toHaveText("Evidence records for test disease alpha");
  await expect(panel.locator("li[data-claim]")).toHaveCount(CLAIMS.length);        // every fixture claim names this disease
  await expect(panel.getByTestId("synthetic-banner")).toBeVisible();
  const id = claimId("two aggregators one study");
  const button = panel.locator(`li[data-claim='${id}']`).getByRole("button");
  await button.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp(`claim=${id.replace(":", "(:|%3A)")}`));
  const drawer = page.getByRole("dialog");
  await expect(drawer).toBeVisible();
  await expect(drawer).toContainText("two aggregators one study");
  for (const t of MUST_NOT_APPEAR) await expect(drawer).not.toContainText(t);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page).not.toHaveURL(/claim=/);
  await expect(button).toBeFocused();                                               // focus returns to the control that opened it
  await page.goBack();                                                              // Back reopens: the open claim is history, not hidden state
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("dialog")).toContainText("two aggregators one study");
  expect(w.errors).toEqual([]);
  expect(w.external()).toEqual([]);
});

test("entity pages without a matching claim, or in a build without the evidence file, show no panel and ask for the file once", async ({ page }) => {
  const w = watch(page);
  const asked: string[] = [];
  page.on("request", (q) => { if (q.url().includes(EVIDENCE)) asked.push(q.url()); });
  await serve(page);
  await page.goto("./#/disease/MONDO:9990002");                                    // no fixture claim names this disease
  await ready(page);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByTestId("entity-claims")).toHaveCount(0);

  await serve(page, [EVIDENCE]);
  asked.length = 0;
  await page.goto("./#/");
  await page.reload();
  await page.goto("./#/disease/MONDO:9990001");
  await ready(page);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByTestId("entity-claims")).toHaveCount(0);
  await page.goto("./#/disease/MONDO:9990002");                                    // same visit, another entity: not asked again
  await expect(page.getByRole("heading", { level: 1, name: /beta/ })).toBeVisible();
  expect(asked.length).toBe(1);
  expect(w.errors).toEqual([]);
});

test("@mobile the evidence panel on a disease page fits 320 px and has no serious accessibility violation", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 760 });
  await serve(page);
  await page.goto("./#/disease/MONDO:9990001");
  await ready(page);
  await page.getByTestId("entity-claims").scrollIntoViewIfNeeded();
  expect(await overflow(page)).toBeLessThanOrEqual(1);
  await page.waitForTimeout(300);
  const r = await new AxeBuilder({ page }).include("[data-testid='entity-claims']").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(r.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);
});
