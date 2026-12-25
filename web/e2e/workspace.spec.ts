// The portable research workspace (src/lib/workspace.ts, pages/intelligence/Workspace.tsx) on the synthetic v4 fixtures:
// projects, private notes, export and import in a clean browser, migration of the old stored format, a newer or corrupt
// stored blob, version drift, refused imports and deletion. Runs without the data bundle; the pure functions have their
// own known-answer tests in workspace_unit.spec.ts.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

// The test server's origin: port 4174 unless PW_PORT says otherwise (playwright.config.ts).
const ORIGIN = `http://localhost:${process.env.PW_PORT ?? 4174}`;

const FIXTURES = fileURLToPath(new URL("./fixtures/", import.meta.url));
const D = (n: number) => `MONDO:999${String(n + 1).padStart(4, "0")}`;
const DIGEST = JSON.parse(readFileSync(FIXTURES + "v4__registry.json", "utf8")).ids_digest as string;
const RESEARCH_ONLY = "Research use only. A similarity between two diseases is an observation about data, not evidence that a treatment for one works for the other, and not a diagnosis or a clinical recommendation.";
const PAIR = `#/intelligence/similarity?a=${D(0)}&b=${D(1)}&sem=none&off=ontology&w=genes:2`;
const WS = "./#/intelligence/workspace";

async function serve(page: Page) {
  await page.route("**/data/**", (route) => {
    const path = new URL(route.request().url()).pathname.split("/data/")[1];
    const file = FIXTURES + path.replace(/\.gz$/, "").replaceAll("/", "__");
    if (!existsSync(file)) return route.fulfill({ status: 404, body: "not found" });
    const body = readFileSync(file);
    return path.endsWith(".gz") ? route.fulfill({ status: 200, contentType: "application/gzip", body: gzipSync(body) })
      : route.fulfill({ status: 200, contentType: "application/json", body });
  });
}
const ready = (page: Page) => page.locator("[data-ready='1']").first().waitFor({ timeout: 30_000 });
async function axe(page: Page) {
  await page.waitForTimeout(300);
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const bad = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.slice(0, 2).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
}
const overflow = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
function watch(page: Page) {
  const errors: string[] = [], outside: string[] = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("request", (r) => { const u = r.url(); if (!u.startsWith(ORIGIN + "/") && !u.startsWith("data:") && !u.startsWith("blob:")) outside.push(u); });
  return { errors, outside };
}
const stored = (page: Page, key = "dig-workspace") => page.evaluate((k) => localStorage.getItem(k), key);
const keys = (page: Page) => page.evaluate(() => Object.keys(localStorage).sort());
/** Put a value in local storage before the app starts, once (not again on a reload). */
const seed = (page: Page, value: string) => page.addInitScript((v) => {
  if (localStorage.getItem("__seeded")) return;
  localStorage.setItem("__seeded", "1");
  localStorage.setItem("dig-workspace", v);
}, value);
const items = (page: Page) => page.locator("[data-testid='workspace-items'] li");
const project = (page: Page) => page.getByTestId("project-select").locator("option:checked");
async function savePair(page: Page) {
  await page.goto("./" + PAIR);
  await ready(page);
  await page.getByRole("button", { name: "Save to workspace" }).click();
  await expect(page.getByRole("button", { name: "Saved to workspace ✓" })).toBeVisible();
  await page.goto(WS);
  await ready(page);
}
async function download(page: Page, testId: string): Promise<{ name: string; text: string }> {
  const [d] = await Promise.all([page.waitForEvent("download"), page.getByTestId(testId).click()]);
  return { name: d.suggestedFilename(), text: readFileSync(await d.path(), "utf8") };
}
const upload = (page: Page, text: string | Buffer, name = "workspace.json") =>
  page.getByTestId("import-file").setInputFiles({ name, mimeType: "application/json", buffer: typeof text === "string" ? Buffer.from(text) : text });
const item = (over: Record<string, unknown> = {}) => ({ id: "pair:test", kind: "pair", title: "beta disorder and gamma disorder", href: `#/intelligence/similarity?a=${D(2)}&b=${D(3)}`,
  saved: "2026-12-20T10:00:00.000Z", projectId: "px", entities: [D(2), D(3)], state: { method: "dig-comparison/2", weights: { genes: 1 }, layersOff: [], textLayer: null, filters: {} },
  sources: [{ key: "genes", schema: "dig-layer/2" }], release: { generated: "2026-01-01T00:00:00+00:00", source: "synthetic fixture", ids_digest: DIGEST, synthetic: true }, limitations: [RESEARCH_ONLY], ...over });
const exportFile = (its: unknown[] = [item()], over: Record<string, unknown> = {}) => JSON.stringify({ schema: "dig-workspace-export/1", version: 1, workspace_schema: "dig-workspace/2",
  exported: "2026-12-21T10:00:00.000Z", notes_redacted: true, projects: [{ id: "px", name: "Shared project", created: "2026-12-20T10:00:00.000Z", updated: "2026-12-20T10:00:00.000Z", description: "" }],
  items: its, notes: [], ...over });

test("a saved comparison is annotated, exported with notes redacted by default, and imported in a clean browser", async ({ page, browser }) => {
  const w = watch(page);
  await serve(page);
  await savePair(page);
  // name the project, annotate the comparison
  await page.getByRole("button", { name: "Rename" }).click();
  await page.getByLabel(/^New name for/).fill("Alpha syndromes");
  await page.getByRole("button", { name: "Save name" }).click();
  await expect(project(page)).toHaveText("Alpha syndromes (1)");
  await expect(items(page)).toHaveCount(1);
  await expect(items(page).first()).toContainText("alpha syndrome type 1 and alpha syndrome type 2");
  await expect(page.getByTestId("item-facts")).toContainText(`${D(0)}, ${D(1)} · method dig-comparison/2 · weights genes 2`);
  await expect(page.getByTestId("item-facts")).toContainText("exploratory, not validated");
  await expect(page.getByTestId("version-drift")).toHaveCount(0);
  const note = page.getByLabel(/private: stays in this browser unless you choose to export it/);
  await note.fill("ask Dr Example about patient cohort 7");
  await note.blur();
  await page.reload();
  await ready(page);
  await expect(note).toHaveValue("ask Dr Example about patient cohort 7");

  // default export: the note is not in the file; everything needed to reproduce the comparison is
  await expect(page.getByTestId("include-notes")).not.toBeChecked();
  const redacted = await download(page, "export-project");
  expect(redacted.name).toBe("dig_workspace_alpha_syndromes.json");
  expect(redacted.text).not.toContain("Dr Example");
  const e = JSON.parse(redacted.text);
  expect(e).toMatchObject({ schema: "dig-workspace-export/1", version: 1, workspace_schema: "dig-workspace/2", notes_redacted: true,
    app: { release: { ids_digest: DIGEST, synthetic: true, source: "synthetic fixture" } } });
  expect(e.projects).toHaveLength(1);
  expect(e.projects[0].name).toBe("Alpha syndromes");
  expect(e.items).toHaveLength(1);
  const x = e.items[0];
  expect(x).not.toHaveProperty("note");
  expect(x).toMatchObject({ kind: "pair", entities: [D(0), D(1)], href: PAIR, projectId: e.projects[0].id,
    state: { method: "dig-comparison/2", weights: { genes: 2, phenotypes: 1 }, layersOff: ["ontology"], textLayer: null, filters: { mode: "v2" } },
    release: { generated: "2026-01-01T00:00:00+00:00", source: "synthetic fixture", ids_digest: DIGEST, synthetic: true } });
  expect(x.sources.map((s: { key: string }) => s.key)).toEqual(["genes", "phenotypes"]);
  expect(x.sources[0]).toMatchObject({ key: "genes", evidence: "curated", class: "biological", schema: "dig-layer/2", ids_digest: DIGEST });
  expect(x.limitations).toContain(RESEARCH_ONLY);
  expect(x.limitations.join(" ")).toContain("chosen by hand and are not validated");
  expect(x.limitations.join(" ")).toContain("SYNTHETIC FIXTURE DATA");
  expect(e.notes.join(" ")).toContain("redistribution restrictions");
  expect(JSON.stringify(e)).not.toMatch(/"(nbr|raw|norm|indptr|score)"/);          // no rows and no results of the bundle

  // opted in: the note is there
  await page.getByTestId("include-notes").check();
  const full = JSON.parse((await download(page, "export-project")).text);
  expect(full.notes_redacted).toBe(false);
  expect(full.items[0].note).toBe("ask Dr Example about patient cohort 7");

  // a clean browser: empty storage, import the redacted file
  const clean = await browser.newContext({ baseURL: ORIGIN + "/" });
  const other = await clean.newPage();
  const w2 = watch(other);
  await serve(other);
  await other.goto(WS);
  await ready(other);
  expect(await stored(other)).toBeNull();
  await expect(other.getByText("Nothing saved yet.")).toBeVisible();
  await upload(other, redacted.text);
  await expect(other.getByTestId("import-done")).toContainText("Imported 1 item into a new project: Alpha syndromes.");
  await expect(other.getByTestId("import-done")).toContainText("Nothing that was already here was changed.");
  await expect(project(other)).toHaveText("Alpha syndromes (1)");
  await expect(items(other)).toHaveCount(1);
  await expect(other.getByTestId("item-facts")).toContainText("method dig-comparison/2");
  await expect(other.getByTestId("version-drift")).toHaveCount(0);                 // same release
  await expect(other.getByLabel(/private: stays in this browser/)).toHaveValue("");
  await other.reload();
  await ready(other);
  await expect(project(other)).toHaveText("Alpha syndromes (1)");
  const blob = JSON.parse((await stored(other))!);
  expect(blob).toMatchObject({ schema: "dig-workspace/2", v: 2 });
  expect(blob.projects.map((p: { name: string }) => p.name)).toEqual(["My workspace", "Alpha syndromes"]);
  expect(blob.projects[1].id).not.toBe(e.projects[0].id);                           // a new identifier, never the file's
  // the imported link reopens the comparison with its settings
  await items(other).first().getByRole("link").click();
  await expect(other.getByTestId("fused-score")).toBeVisible();
  await expect(other).toHaveURL(/off=ontology&w=genes:2/);
  await expect(other.getByRole("button", { name: "Saved to workspace ✓" })).toBeVisible();
  expect(w2.errors).toEqual([]);
  expect(w2.outside).toEqual([]);
  await clean.close();
  expect(w.errors).toEqual([]);
  expect(w.outside).toEqual([]);
});

test("the research summary is readable markdown with the research-only sentence, and leaves private notes out by default", async ({ page }) => {
  await serve(page);
  await savePair(page);
  const note = page.getByLabel(/private: stays in this browser/);
  await note.fill("not for sharing");
  await note.blur();
  const md = await download(page, "export-summary");
  expect(md.name).toBe("dig_workspace_my_workspace_summary.md");
  expect(md.text).toContain("# Research summary: My workspace");
  expect(md.text).toContain(RESEARCH_ONLY);
  expect(md.text).toContain("### 1. alpha syndrome type 1 and alpha syndrome type 2");
  expect(md.text).toContain(`- Entities: \`${D(0)}\`, \`${D(1)}\``);
  expect(md.text).toContain("- Scoring method: `dig-comparison/2`");
  expect(md.text).toContain("- Weights: genes 2, phenotypes 1 (chosen by hand: exploratory, not validated)");
  expect(md.text).toContain("- Layers switched off: ontology");
  expect(md.text).toContain(DIGEST.slice(0, 16));
  expect(md.text).toContain("SYNTHETIC FIXTURE DATA");
  expect(md.text).toContain(`- Link in the app: \`${PAIR}\` (${ORIGIN}/${PAIR})`);
  expect(md.text).not.toContain("not for sharing");
  await page.getByTestId("include-notes").check();
  expect((await download(page, "export-summary")).text).toContain("- Private note: not for sharing");
});

test("old schema: a version 1 workspace is migrated into the default project and storage is rewritten as version 2", async ({ page }) => {
  const v1 = JSON.stringify({ v: 1, items: [
    { id: `pair:${D(0)}|${D(1)}||ontology|none|legacy`, kind: "pair", title: "alpha syndrome type 1 and alpha syndrome type 2", saved: "2026-12-10T08:00:00.000Z",
      href: `#/intelligence/similarity?a=${D(0)}&b=${D(1)}&sem=none&off=ontology&mode=legacy`, data: { weights: { genes: 1, phenotypes: 1 }, method: "dig-fusion/1" } },
    { id: "search:alpha", kind: "search", title: "Search: alpha", href: "#/intelligence/search?q=alpha", saved: "2026-12-11T08:00:00.000Z" }] });
  const w = watch(page);
  await serve(page);
  await seed(page, v1);
  await page.goto(WS);
  await ready(page);
  await expect(project(page)).toHaveText("My workspace (2)");
  await expect(items(page)).toHaveCount(2);
  await expect(page.locator("[data-group='pair'] li")).toContainText("alpha syndrome type 1 and alpha syndrome type 2");
  await expect(page.locator("[data-group='pair']").getByTestId("item-facts")).toContainText(`${D(0)}, ${D(1)} · method dig-fusion/1 · equal weights · layers off: ontology`);
  await expect(page.locator("[data-group='search'] li")).toContainText("Search: alpha");
  await expect(page.getByTestId("workspace-migrated")).toContainText("Nothing was lost");
  const blob = JSON.parse((await stored(page))!);
  expect(blob).toMatchObject({ schema: "dig-workspace/2", v: 2, current: "default", projects: [{ id: "default", name: "My workspace" }] });
  expect(blob.items).toHaveLength(2);
  expect(blob.items[0]).toMatchObject({ projectId: "default", note: "", saved: "2026-12-10T08:00:00.000Z", entities: [D(0), D(1)], state: { method: "dig-fusion/1", layersOff: ["ontology"] } });
  expect(await stored(page, "dig-workspace-before-v2")).toBe(v1);                   // the old blob is kept beside it
  // the migrated pair is still recognised as saved on its page, and still works after a reload
  await page.reload();
  await ready(page);
  await expect(items(page)).toHaveCount(2);
  await expect(page.getByTestId("workspace-migrated")).toHaveCount(0);
  await page.locator("[data-group='pair'] li").getByRole("link").click();
  await expect(page.getByRole("button", { name: "Saved to workspace ✓" })).toBeVisible();
  expect(w.errors).toEqual([]);
});

test("a workspace written by a newer version is shown as read-only and its stored blob is not overwritten", async ({ page }) => {
  const newer = JSON.stringify({ schema: "dig-workspace/3", v: 3, boards: [{ id: "b1", cards: ["something this version cannot read"] }] });
  await serve(page);
  await seed(page, newer);
  await page.goto(WS);
  await ready(page);
  await expect(page.getByTestId("workspace-newer")).toContainText("written by a newer version of the app");
  await expect(page.getByTestId("workspace-newer")).toContainText("the stored data is untouched");
  for (const name of ["New project", "Rename", "Delete project"]) await expect(page.getByRole("button", { name, exact: true })).toBeDisabled();
  await expect(page.getByTestId("import-file")).toBeDisabled();
  await page.goto("./" + PAIR);
  await ready(page);
  await expect(page.getByRole("button", { name: "Save to workspace" })).toBeDisabled();
  await page.goto(WS);
  await page.reload();
  await ready(page);
  expect(await stored(page)).toBe(newer);
  expect(await keys(page)).toEqual(["__seeded", "dig-workspace"]);
});

test("a corrupt stored workspace is kept under a backup key, and the workspace starts again and works", async ({ page }) => {
  const corrupt = '{"v":2,"items":[{"id":"pair:x","title":"half a rec';
  await serve(page);
  await seed(page, corrupt);
  await page.goto(WS);
  await ready(page);
  await expect(page.getByTestId("workspace-backup")).toContainText("Nothing was thrown away");
  const backup = (await keys(page)).filter((k) => k.startsWith("dig-workspace-corrupt-"));
  expect(backup).toHaveLength(1);
  expect(backup[0]).toMatch(/^dig-workspace-corrupt-\d{13}$/);
  await expect(page.getByTestId("workspace-backup")).toContainText(backup[0]);
  expect(await stored(page, backup[0])).toBe(corrupt);
  await savePair(page);
  await expect(items(page)).toHaveCount(1);
  expect(JSON.parse((await stored(page))!)).toMatchObject({ schema: "dig-workspace/2", v: 2 });
  await page.reload();
  await ready(page);
  expect((await keys(page)).filter((k) => k.startsWith("dig-workspace-corrupt-"))).toEqual(backup);     // one copy, not one per visit
  expect(await stored(page, backup[0])).toBe(corrupt);
});

test("blocked storage: the workspace works in memory and says that nothing will persist", async ({ page }) => {
  await serve(page);
  await page.addInitScript(() => { Storage.prototype.setItem = () => { throw new DOMException("quota", "QuotaExceededError"); }; });
  await savePair(page);                       // goto keeps the single-page app alive between hash routes, so the item is still in memory
  await expect(page.getByTestId("workspace-memory")).toContainText("nothing will persist");
  await expect(items(page)).toHaveCount(1);
  expect(await stored(page)).toBeNull();
});

test("version drift: an item saved on another release is imported and marked", async ({ page }) => {
  await serve(page);
  await page.goto(WS);
  await ready(page);
  const other = "0".repeat(64);
  await upload(page, exportFile([item({ release: { generated: "2025-06-01T00:00:00+00:00", source: "an older build", ids_digest: other, synthetic: false } }), item({ id: "pair:same", title: "same release pair" })]));
  await expect(page.getByTestId("import-done")).toContainText("Imported 2 items into a new project: Shared project.");
  await expect(page.getByTestId("import-done")).toContainText("1 item was saved on another release: results may differ.");
  await expect(items(page)).toHaveCount(2);
  await expect(page.getByTestId("version-drift")).toHaveCount(1);
  await expect(page.locator("li[data-item='pair:test']").getByTestId("version-drift")).toHaveText("saved on another release: results may differ");
  await page.reload();
  await ready(page);
  await expect(page.locator("li[data-item='pair:test']").getByTestId("version-drift")).toBeVisible();
  const blob = JSON.parse((await stored(page))!);
  expect(blob.items.map((x: { version_drift?: boolean }) => x.version_drift === true)).toEqual([true, false]);
  expect((await download(page, "export-summary")).text).toContain("**saved on another release: results may differ**");
});

test("refused imports leave existing work untouched; markup in a title is shown as text", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await savePair(page);
  const note = page.getByLabel(/private: stays in this browser/);
  await note.fill("my own work");
  await note.blur();
  const before = await stored(page);
  const refused = async (text: string | Buffer, why: RegExp) => {
    await upload(page, text);
    const box = page.getByTestId("import-rejected");
    await expect(box).toContainText("Nothing was imported and nothing was changed.");
    await expect(box).toContainText(why);
    expect(await stored(page)).toBe(before);
    await expect(project(page)).toHaveText("My workspace (1)");
  };
  await refused(Buffer.alloc(2 * 1024 * 1024 + 10, "a"), /larger than 2 MB/);
  await refused("{ this is not json", /not valid JSON/);
  await refused(JSON.stringify({ schema: "dig-comparison-export/1", items: [item()] }), /not a workspace export/);
  await refused(exportFile([item()], { schema: "dig-workspace-export/9", version: 9 }), /written by a newer version of the app/);
  await refused(exportFile([item({ href: "javascript:alert(document.domain)" })]), /No item in the file passed the checks/);
  await expect(page.getByTestId("import-skipped")).toContainText("its link is not an in-app link");
  await refused(exportFile([item({ href: "https://example.org/#/intelligence" })]), /No item in the file passed the checks/);
  await refused(exportFile([item({ entities: ["MONDO:1'; DROP TABLE"] })]), /No item in the file passed the checks/);
  await refused(exportFile().replace('"schema"', '"__proto__":{"polluted":"yes"},"schema"'), /reserved key “__proto__”/);
  expect(await page.evaluate(() => ({} as Record<string, unknown>).polluted)).toBeUndefined();
  await refused(exportFile(Array.from({ length: 2001 }, (_, i) => item({ id: `i${i}` }))), /more than 2,000 items/);
  await expect(page.getByTestId("import-report")).toHaveAttribute("aria-live", "polite");

  // a file that is accepted, with markup and control characters in its text: shown as text, nothing runs, one bad item skipped
  const title = "<img src=x onerror=\"window.__xss=1\"><script>window.__xss=1</script> pair";
  await upload(page, exportFile([item({ title: title + "\u0000\u0007", note: "<b>their note</b>" }), item({ id: "bad", title: "bad link", href: "#/x?u=javascript:alert(1)" })],
    { projects: [{ id: "px", name: "<i>My workspace</i>", created: "x", updated: "x", description: "<script>window.__xss=1</script>" }] }));
  await expect(page.getByTestId("import-done")).toContainText("Imported 1 item into a new project: <i>My workspace</i>.");
  await expect(page.getByTestId("import-skipped")).toContainText("“bad link”: its link is not an in-app link");
  await expect(project(page)).toHaveText("<i>My workspace</i> (1)");
  await expect(items(page).first().getByRole("link")).toHaveText(title);
  await expect(page.locator("main img[src='x'], main script, main i, main b")).toHaveCount(0);
  await expect(page.getByLabel(/private: stays in this browser/)).toHaveValue("<b>their note</b>");
  expect(await page.evaluate(() => (window as unknown as { __xss?: number }).__xss)).toBeUndefined();
  // the earlier project and its note are as they were
  await page.getByTestId("project-select").selectOption({ label: "My workspace (1)" });
  await expect(items(page)).toHaveCount(1);
  await expect(page.getByLabel(/private: stays in this browser/)).toHaveValue("my own work");
  const after = JSON.parse((await stored(page))!), was = JSON.parse(before!);
  expect(after.projects[0]).toEqual(was.projects[0]);
  expect(after.items[0]).toEqual(was.items[0]);
  expect(w.errors).toEqual([]);
  expect(w.outside).toEqual([]);
});

test("projects: create, switch, save into the current one, and delete with its items after confirmation", async ({ page }) => {
  await serve(page);
  await savePair(page);
  // keyboard only: open the form, type, Enter
  await page.getByRole("button", { name: "New project", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByLabel("Name of the new project")).toBeFocused();
  await page.keyboard.type("Second project");
  await page.keyboard.press("Enter");
  await expect(project(page)).toHaveText("Second project (0)");
  await expect(page.getByText("Nothing saved yet.")).toBeVisible();
  // a name that exists is refused with a message
  await page.getByRole("button", { name: "New project", exact: true }).click();
  await page.getByLabel("Name of the new project").fill("My workspace");
  await page.getByRole("button", { name: "Create" }).click();
  await expect(page.getByRole("alert")).toContainText("There is already a project called “My workspace”.");
  await page.getByRole("button", { name: "Cancel" }).click();
  const desc = page.getByTestId("project-description");
  await desc.fill("pairs to look at again");
  await desc.blur();
  // a save goes into the current project; the same pair is in both projects, each with its own copy
  await page.goto("./" + PAIR);
  await ready(page);
  await page.getByRole("button", { name: "Save to workspace" }).click();
  await page.goto(`./#/intelligence/atlas?sel=${D(0)}`);
  await ready(page);
  await page.getByRole("button", { name: "Save to workspace" }).click();
  await page.goto(WS);
  await ready(page);
  await expect(project(page)).toHaveText("Second project (2)");
  await expect(page.locator("[data-group='pair'] li")).toHaveCount(1);
  await expect(page.locator("[data-group='disease'] li")).toHaveCount(1);
  await expect(desc).toHaveValue("pairs to look at again");
  // one item deleted
  await page.locator("[data-group='disease']").getByRole("button", { name: /^Remove / }).click();
  await expect(items(page)).toHaveCount(1);
  // delete the project: dismissed first (nothing happens), then confirmed
  let answer = false, asked = "";
  page.on("dialog", (d) => { asked = d.message(); void (answer ? d.accept() : d.dismiss()); });
  await page.getByRole("button", { name: "Delete project" }).click();
  expect(asked).toContain("Delete the project “Second project” and its 1 saved item");
  await expect(project(page)).toHaveText("Second project (1)");
  answer = true;
  await page.getByRole("button", { name: "Delete project" }).click();
  await expect(project(page)).toHaveText("My workspace (1)");
  await expect(page.getByTestId("project-select").locator("option")).toHaveCount(1);
  const blob = JSON.parse((await stored(page))!);
  expect(blob.projects.map((p: { name: string }) => p.name)).toEqual(["My workspace"]);
  expect(blob.items).toHaveLength(1);
  expect(blob.items[0].projectId).toBe(blob.projects[0].id);
  // deleting the last project removes its items and leaves an empty default
  await page.getByRole("button", { name: "Delete project" }).click();
  await expect(project(page)).toHaveText("My workspace (0)");
  await page.reload();
  await ready(page);
  await expect(page.getByText("Nothing saved yet.")).toBeVisible();
  expect(JSON.parse((await stored(page))!).items).toEqual([]);
});

test("phone: the workspace with projects, notes and an import report fits 390 and 320 px and has no serious a11y violation @mobile", async ({ page }) => {
  const w = watch(page);
  await serve(page);
  await savePair(page);
  await upload(page, exportFile([item({ release: { generated: null, source: null, ids_digest: "0".repeat(64), synthetic: false } }), item({ id: "bad", title: "bad link", href: "javascript:alert(1)" }),
    item({ id: "search:x", kind: "search", title: "Search: " + "averyveryverylongwordwithoutanybreak".repeat(4), href: "#/intelligence/search?q=x" })],
  { projects: [{ id: "px", name: "A shared project with a rather long name to wrap on a phone", created: "x", updated: "x", description: "" }] }));
  await expect(page.getByTestId("import-done")).toBeVisible();
  await expect(page.getByTestId("version-drift")).toHaveCount(1);
  await page.getByRole("button", { name: "New project", exact: true }).click();
  await expect(page.getByLabel("Name of the new project")).toBeVisible();
  await page.getByRole("button", { name: "Cancel" }).click();
  expect(await overflow(page)).toBeLessThanOrEqual(1);
  await axe(page);
  // form text is 16 px on a touch screen (iOS zooms on smaller text) and the small controls have the larger hit area
  for (const sel of ["[data-testid='project-select']", "textarea", "[data-testid='project-description']"])
    expect(await page.locator(sel).first().evaluate((el) => getComputedStyle(el).fontSize), sel).toBe("16px");
  expect(await page.getByRole("button", { name: /^Remove / }).first().evaluate((el) => el.classList.contains("tap"))).toBe(true);
  await page.setViewportSize({ width: 320, height: 640 });
  await page.waitForTimeout(150);
  expect(await overflow(page)).toBeLessThanOrEqual(1);
  expect(w.errors).toEqual([]);
  expect(w.outside).toEqual([]);
});
