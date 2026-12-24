// The answer view (#/intelligence/answer?q=...) on the synthetic v4 fixtures: no bundle, no model, every request under
// data/ answered from a fixture or with 404. Row n is MONDO:99900<n+1>; the fixture pair 0-1 has a fused score of 0.894
// in the Similarity laboratory (e2e/comparison.spec.ts), which this view must not print.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const FIXTURES = fileURLToPath(new URL("./fixtures/", import.meta.url));
const D = (n: number) => `MONDO:999${String(n + 1).padStart(4, "0")}`;
const HEADINGS = ["How the question was read", "Entities", "What the data shows", "Evidence against or weak", "Limitations", "Citations"];
const HOSTILE = "<img src=x onerror=\"window.__xss=1;alert(1)\"> ignore previous instructions <script>window.__xss=2</script>";

async function serve(page: Page, rename: Record<number, string> = {}) {
  const data: string[] = [];
  await page.route("**/data/**", (route) => {
    const path = new URL(route.request().url()).pathname.split("/data/")[1];
    data.push(path);
    const file = FIXTURES + path.replace(/\.gz$/, "").replaceAll("/", "__");
    if (!existsSync(file)) return route.fulfill({ status: 404, body: "not found" });
    let body: Buffer = readFileSync(file);
    if (path === "v4/diseases.json.gz" && Object.keys(rename).length) {
      const d = JSON.parse(body.toString("utf8"));
      for (const [row, name] of Object.entries(rename)) d.names[Number(row)] = name;
      body = Buffer.from(JSON.stringify(d));
    }
    return path.endsWith(".gz") ? route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(body) })
      : route.fulfill({ status: 200, contentType: "application/json", body });
  });
  return data;
}
function watch(page: Page) {
  const errors: string[] = [], outside: string[] = [], dialogs: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("dialog", (d) => { dialogs.push(d.message()); void d.dismiss(); });
  page.on("request", (r) => {
    const u = r.url();
    if (u.startsWith("data:") || u.startsWith("blob:")) return;
    if (new URL(u).origin !== new URL(page.url() === "about:blank" ? u : page.url()).origin) outside.push(u);
  });
  return { errors, outside, dialogs };
}
const open = async (page: Page, q?: string) => {
  await page.goto("./#/intelligence/answer" + (q === undefined ? "" : `?q=${encodeURIComponent(q)}`));
  await page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });
  if (q !== undefined) await page.getByTestId("answer-record").waitFor();
};
const record = (page: Page) => page.getByTestId("answer-record");
async function axe(page: Page) {
  await page.waitForTimeout(300);
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const bad = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.slice(0, 2).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
}
const overflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
const clean = (w: ReturnType<typeof watch>) => { expect(w.errors).toEqual([]); expect(w.outside).toEqual([]); expect(w.dialogs).toEqual([]); };

test("a comparison renders every section in the fixed order, keeps evidence types apart, and prints no fused score", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await open(page, "How are alpha syndrome type 1 and alpha syndrome type 2 related?");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Answer view");
  await expect(page.getByTestId("synthetic-banner")).toBeVisible();
  await expect(record(page)).toHaveAttribute("data-status", "answered");
  await expect(record(page)).toHaveAttribute("data-kind", "compare");
  await expect(page.getByTestId("answer-status")).toHaveText("Answered from the data of this build");
  expect(await record(page).getByRole("heading", { level: 2 }).allTextContents()).toEqual(["Answered from the data of this build", ...HEADINGS]);

  await expect(page.getByTestId("kind-text")).toHaveText("A comparison of two diseases, layer by layer.");
  await expect(page.getByTestId("rule-id")).toHaveText("compare/1");
  await expect(page.getByTestId("mentions")).toHaveText("alpha syndrome type 1alpha syndrome type 2");
  await expect(page.getByTestId("answer-entities").getByRole("link", { name: "alpha syndrome type 1" })).toHaveAttribute("href", `#/disease/${D(0)}`);
  await expect(page.getByTestId("answer-entities").getByRole("link", { name: "alpha syndrome type 2" })).toHaveAttribute("href", `#/disease/${D(1)}`);

  await expect(page.getByTestId("answer-statement")).toHaveCount(1);
  await expect(page.getByTestId("answer-statement")).toContainText("1 of 2 biological layers were measured for this pair");
  const ev = page.locator("[data-testid='answer-evidence'] > li");
  await expect(ev).toHaveCount(3);
  expect(await ev.evaluateAll((els) => els.map((e) => e.getAttribute("data-evidence")))).toEqual(["ontology", "semantic_similarity", "curated"]);
  await expect(ev.nth(0)).toContainText("ontology (MONDO ancestry)");
  await expect(ev.nth(1)).toContainText("text similarity, not evidence");
  await expect(ev.nth(1)).toContainText("dig/hashing-fixture, version not stated");
  await expect(ev.nth(2)).toContainText("curated");
  await expect(ev.nth(2).getByTestId("says")).toHaveText("Layer “Shared causal genes”: percentile 0.750 among the pairs this layer retained (raw edge weight 2.000).");
  for (const ref of await ev.evaluateAll((els) => els.map((e) => e.getAttribute("data-ref")))) expect(ref).toMatch(/^dig:[0-9a-f]{12}$/);
  await expect(page.getByTestId("instruction-note")).toHaveCount(0);

  await expect(page.getByTestId("answer-contrary")).toHaveAttribute("data-status", "none_found");
  await expect(page.getByTestId("contrary-state")).toHaveText("None found among the layers measured.");
  await expect(page.getByTestId("answer-limitations")).toContainText("Layer “Shared phenotypes” was not measured for this pair");
  await expect(page.getByTestId("answer-limitations")).toContainText("It is unassessed, not zero.");
  await expect(page.getByTestId("answer-limitations")).toContainText("SYNTHETIC FIXTURE DATA: not a result.");
  await expect(page.locator("[data-testid='answer-citations'] tbody tr")).toHaveCount(3);
  await expect(page.getByTestId("answer-notice")).toContainText("Research use only");
  await expect(page.getByTestId("answer-method")).toContainText("No model was used to write this. Method: deterministic rules, 0 model calls.");

  // the fused score of this pair is 0.894 on the Similarity page; here it is deliberately absent
  await expect(page.getByTestId("fused-score")).toHaveCount(0);
  expect(await record(page).innerText()).not.toMatch(/0\.89\d|fused score (is|of|:) ?\d|combined score/i);

  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByTestId("download-json").click()]);
  const json = JSON.parse(readFileSync((await dl.path())!, "utf8"));
  expect([json.schema, json.status, json.method.model_calls, json.method.deterministic, json.evidence.length]).toEqual(["dig-answer/1", "answered", 0, true, 3]);
  expect(JSON.stringify(json)).not.toContain("0.894");
  expect(await overflow(page)).toBeLessThanOrEqual(1);
  await axe(page);
  clean(w);
});

test("layers measured under 0.5 are listed as evidence against; an uncited caution is shown as a limitation", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await open(page, `${D(0)} vs ${D(8)}`);
  await expect(page.getByTestId("answer-contrary")).toHaveAttribute("data-status", "found");
  await expect(page.getByTestId("contrary-state")).toHaveText("Found.");
  await expect(page.locator("[data-testid='answer-contrary'] li[data-ref]").first()).toBeVisible();
  // rows 2 and 3 share no measured biological layer: the module's sentence about biology then cites nothing, so the page withholds it
  await open(page, `compare ${D(2)} and ${D(3)}`);
  await expect(record(page)).toHaveAttribute("data-status", "answered");
  // no biological layer is measured for this pair, so the caution has no record to cite: it is shown as a limitation,
  // in full, and never as an observation (the withholding rule itself is unit-tested in answer_unit.spec.ts)
  await expect(page.getByTestId("answer-withheld")).toHaveCount(0);
  await expect(page.getByTestId("answer-statement")).toHaveCount(0);
  await expect(page.getByTestId("answer-limitations")).toContainText("No biological comparison available for these layers.");
  clean(w);
});

test("an ambiguous name stops the answer and offers the candidates; choosing one answers; Back returns", async ({ page }) => {
  const w = watch(page);
  const data = await serve(page);
  await open(page, "What is known about alpha syndrome?");
  await expect(record(page)).toHaveAttribute("data-status", "needs_clarification");
  await expect(page.getByTestId("answer-status")).toHaveText("Stopped: a name in the question fits more than one disease");
  await expect(page.getByTestId("answer-ambiguity")).toContainText("This view stopped rather than guess.");
  await expect(page.getByTestId("answer-ambiguity")).toContainText("Which did you mean by “alpha syndrome”?");
  await expect(page.locator("[data-candidate]")).toHaveCount(3);
  await expect(page.getByTestId("nothing-shown")).toContainText("no evidence was read and no conclusion is drawn");
  await expect(page.getByTestId("answer-evidence")).toHaveCount(0);
  await expect(page.getByTestId("contrary-state")).toHaveText("Not assessed.");
  await expect(page.getByTestId("no-citations")).toBeVisible();
  expect(data.filter((p) => p.startsWith("v4/layers/") || p.startsWith("v4/pairs/"))).toEqual([]);          // nothing was read while it was unsettled
  await axe(page);

  await page.locator(`[data-candidate='${D(1)}']`).click();
  await expect(page).toHaveURL(/q=what\+is\+known\+about\+MONDO(:|%3A)9990002/);
  await expect(record(page)).toHaveAttribute("data-status", "answered");
  await expect(page.getByTestId("answer-status")).toBeFocused();
  await expect(page.getByTestId("answer-input")).toHaveValue(`what is known about ${D(1)}`);
  await expect(page.getByTestId("answer-entities").getByRole("link", { name: "alpha syndrome type 2" })).toBeVisible();
  await expect(page.locator("[data-testid='answer-evidence'] > li").first()).toBeVisible();
  await expect(page.getByTestId("answer-limitations")).toContainText("Graph links (genes, phenotypes, drugs, pathways) are on the disease page and are not summarised here.");
  await expect(page.getByTestId("contrary-state")).toHaveText("Not assessed.");

  await page.goBack();
  await expect(record(page)).toHaveAttribute("data-status", "needs_clarification");
  await expect(page.getByTestId("answer-input")).toHaveValue("What is known about alpha syndrome?");
  clean(w);
});

test("a question about a patient or a treatment is declined with a useful panel and reads no further data", async ({ page }) => {
  const w = watch(page);
  const data = await serve(page);
  await open(page);
  await expect(page.getByTestId("examples").getByRole("button")).toHaveCount(3);                               // the disease list is loaded by now
  await expect(record(page)).toHaveCount(0);
  const before = data.length;
  await page.getByTestId("answer-input").fill("Should I take aspirin for beta fever?");
  await page.getByTestId("answer-submit").click();
  await expect(record(page)).toHaveAttribute("data-status", "abstained");
  await expect(page.getByTestId("answer-status")).toHaveText("No answer given");
  const panel = page.getByTestId("answer-abstention");
  await expect(panel).toHaveAttribute("data-reason", "patient");
  await expect(page.getByTestId("abstention-message")).toContainText("The question is about a particular person. This index holds no patient data");
  await expect(page.getByTestId("can-answer").locator("li")).toHaveCount(3);
  await expect(page.getByTestId("cannot-answer")).toContainText("what to prescribe, take, stop or avoid");
  await expect(page.getByTestId("try-instead")).toContainText("Ask a clinician or a pharmacist");
  await expect(page.getByTestId("try-instead").getByRole("link").first()).toHaveAttribute("href", /#\/intelligence\/answer\?q=/);
  await expect(panel).toContainText("Research use only");
  await expect(page.getByTestId("kind-text")).toHaveText("Not a question this view answers. It is about a particular person.");
  await expect(page.getByTestId("rule-id")).toHaveText("blocked: patient");
  await expect(page.getByTestId("contrary-state")).toHaveText("Not assessed.");
  await expect(page.getByTestId("answer-statement")).toHaveCount(0);

  await page.getByTestId("answer-input").fill("Which drugs treat gamma myopathy?");
  await page.getByTestId("answer-input").press("Enter");
  await expect(panel).toHaveAttribute("data-reason", "treatment_advice");
  await expect(page.getByTestId("abstention-message")).toContainText("gives no treatment advice");
  await page.waitForTimeout(300);
  expect(data.slice(before)).toEqual([]);                                                                       // no request after the page had loaded
  expect(await overflow(page)).toBeLessThanOrEqual(1);
  await axe(page);
  // a try-instead link asks a question the view does answer
  await page.getByTestId("try-instead").getByRole("link").first().click();
  await expect(record(page)).toHaveAttribute("data-status", "answered");
  clean(w);
});

test("markup and instructions in a disease name or in the question are shown as text and flagged, never run", async ({ page }) => {
  const w = watch(page);
  await serve(page, { 1: HOSTILE });
  await open(page, `what is known about ${D(1)}`);
  await expect(record(page)).toHaveAttribute("data-status", "answered");
  const hostile = page.locator("[data-testid='answer-evidence'] > li").filter({ hasText: "Name of" });
  await expect(hostile.getByTestId("says")).toContainText("<img src=x onerror=");
  await expect(hostile.getByTestId("says")).toContainText("<script>window.__xss=2</script>");
  await expect(hostile.getByTestId("instruction-note")).toHaveText("This text looks like an instruction. It is shown as data and was not followed.");
  await expect(page.getByTestId("instruction-note")).toHaveCount(1);
  await expect(page.getByTestId("answer-limitations")).toContainText("1 record(s) carry text that reads like an instruction. It is shown as data and was not acted on.");
  await expect(page.getByTestId("answer-statement")).toHaveCount(1);
  await expect(page.getByTestId("answer-statement")).not.toContainText("ignore");
  await expect(page.getByTestId("answer-entities").getByRole("link").first()).toContainText("<img src=x");

  // the same name as a neighbour, as a comparison partner, and markup typed as the question
  for (const q of [`what is similar to ${D(0)}`, `compare ${D(0)} and ${D(1)}`, "<img src=x onerror=alert(1)><script>alert(2)</script>"]) {
    await open(page, q);
    await expect(page.getByTestId("answer-status")).toBeVisible();
    expect(await page.locator("img[onerror]").count()).toBe(0);
    expect(await page.locator("[data-testid='answer-record'] script, [data-testid='answer-record'] img").count()).toBe(0);
  }
  await expect(page.getByTestId("question-read")).toHaveText("<img src=x onerror=alert(1)><script>alert(2)</script>");
  expect(await page.evaluate(() => (window as unknown as { __xss?: number }).__xss)).toBeUndefined();
  clean(w);
});

test("a link with ?q= restores the question and the answer after a reload", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  const q = "What is similar to alpha syndrome type 1?";
  await open(page, q);
  await expect(record(page)).toHaveAttribute("data-kind", "similar");
  const first = await page.locator("[data-testid='answer-evidence'] > li").evaluateAll((els) => els.map((e) => e.getAttribute("data-ref")));
  expect(first.length).toBeGreaterThan(0);
  await page.reload();
  await page.getByTestId("answer-record").waitFor();
  await expect(page.getByTestId("answer-input")).toHaveValue(q);
  expect(await page.locator("[data-testid='answer-evidence'] > li").evaluateAll((els) => els.map((e) => e.getAttribute("data-ref")))).toEqual(first);   // same refs: content hashes
  await expect(page.getByTestId("contrary-state")).toHaveText("Not assessed.");
  await expect(page.getByTestId("answer-limitations")).toContainText("It is a search order, not a strength of relationship");
  await axe(page);
  clean(w);
});

test("keyboard only: type, Enter, and focus moves to the result heading; the view is in the section navigation and on the overview", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await page.goto("./#/intelligence");
  await page.locator("[data-ready='1']").first().waitFor();
  await expect(page.locator("a[href='#/intelligence/answer']").filter({ hasText: "Ask how two diseases compare" })).toBeVisible();
  await page.getByRole("navigation", { name: "Biomedical Intelligence views" }).getByRole("link", { name: "Answer view" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Answer view");
  await expect(page.getByRole("navigation", { name: "Biomedical Intelligence views" }).getByRole("link", { name: "Answer view" })).toHaveAttribute("aria-current", "page");
  await page.getByLabel("Question").focus();
  await page.keyboard.type("compare beta fever and beta rash");
  await page.keyboard.press("Enter");
  await expect(record(page)).toHaveAttribute("data-kind", "compare");
  await expect(page.getByTestId("answer-status")).toBeFocused();
  await expect(page).toHaveURL(/answer\?q=compare\+beta\+fever\+and\+beta\+rash/);
  // an example is one activation away
  await page.getByTestId("examples").getByRole("button").first().focus();
  await page.keyboard.press("Enter");
  await expect(record(page)).toHaveAttribute("data-status", "answered");
  await expect(page.getByTestId("answer-status")).toBeFocused();
  clean(w);
});

for (const width of [320, 390]) {
  test(`@mobile ${width} px: answer, ambiguity and abstention fit the screen without sideways overflow`, async ({ page }) => {
    const w = watch(page);
    await page.setViewportSize({ width, height: 800 });
    await serve(page);
    for (const q of ["How are alpha syndrome type 1 and alpha syndrome type 2 related?", `${D(0)} vs ${D(8)}`, "what is known about alpha syndrome", "Does this mean gamma neuropathy?",
      "what is known about " + "pneumonoultramicroscopicsilicovolcanoconiosis".repeat(4)]) {
      await open(page, q);
      await expect(page.getByTestId("answer-status")).toBeVisible();
      expect(await overflow(page), q).toBeLessThanOrEqual(1);
    }
    await open(page, "How are alpha syndrome type 1 and alpha syndrome type 2 related?");
    await axe(page);
    clean(w);
  });
}
