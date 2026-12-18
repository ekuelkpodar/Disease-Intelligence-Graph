# Deploying to diseaseintelligencegraph.com (Cloudflare Pages + R2)

The site is published in two parts:

| Part | Where | Address |
|---|---|---|
| The app (HTML, JS, CSS, a few hundred files) | Cloudflare Pages, project `disease-intelligence-graph` | `https://diseaseintelligencegraph.com` |
| The data bundle (`web/public/data`, about 605 MB, one file per disease, gene and drug) | R2 bucket `dig-data` | `https://data.diseaseintelligencegraph.com` |

The bundle does not fit on Pages: a Pages site on the Free plan may hold 20,000 files of at most 25 MiB each. The app
is built with `VITE_DATA_BASE` set to the data host, so it fetches every data file from R2 (`web/src/lib/data.ts`).

**Status: written, not yet run.** `scripts/deploy_cloudflare.sh` was written without the data bundle and without
access to the Cloudflare account. What was checked: the script parses, `check` stops when there is no bundle, the app
builds with the data host baked in, and the default build still passes the fixture tests. The upload, the CORS
command and the Pages deploy have not been run. Expect to fix small things on the first run.

## Before the first publish

Publishing the bundle redistributes every source in it, and the site is public.

1. Run `make web-audit`. It parses every JSON file in `web/public/data` and fails if it finds a local-only source
   (the `LOCAL_ONLY_EDGE_SOURCES` list in `dig/store.py`: HMDB, CTD, FooDB, DisGeNET, LOINC, HuRI, BioPlex, Deng,
   ClinicalTrials.gov, Nightingale, OmniPath) as an edge source, an identifier, a named field, a file name, or the
   FooDB food-names flag. `make deploy` runs the same audit first and uploads nothing if it fails.
   The audit has limits, listed at the top of `dig/web_audit.py`: it does not look inside binary files, and it cannot
   see a row that came from a local-only source but carries no source name or identifier. It has been run on
   synthetic test data only, never on the real bundle, so read its output the first time.
   The web exporter removes local-only sources itself (`shippable_edges` in `dig/web_entities.py`): a link whose
   only sources are local-only is not exported, a link with other sources keeps those, and LOINC codes are no longer
   written to phenotype files. So `make web` must be re-run before deploying; a bundle built before 2026-12-03 was
   not filtered and is expected to fail the audit. The filter prints how many links it dropped, and the counts are in
   `reports/web_export.json` under `local_only_filter`. Expect the metabolite and diagnostic-signal layers to shrink
   if the graph holds HMDB or LOINC links.
2. Read the `license` and `redistribute` fields in `sources.yaml` for the sources that do ship, and keep the
   attribution the app's Methods page shows.

## One-time setup (Cloudflare dashboard and your machine)

1. **Enable R2.** Cloudflare dashboard → R2 object storage → enable it. Done on 2026-12-03: the bucket `dig-data`
   exists, so steps 1 and 2 can be skipped. Ekue reported step 4 (the data host) as done too; it was not checked
   from the build container.
2. **Log in and create the bucket.**
   ```sh
   cd web
   npx wrangler login
   npx wrangler r2 bucket create dig-data
   ```
3. **Give rclone access to R2.** In the dashboard: R2 → Manage API tokens → create a token with Object Read & Write
   on `dig-data`. Then `rclone config` → new remote named `r2`, type `s3`, provider `Cloudflare`, the token's access
   key and secret, and the endpoint `https://<account id>.r2.cloudflarestorage.com`. Keep the keys out of the
   repository.
4. **Connect the data host.** R2 → `dig-data` → Settings → Custom Domains → add `data.diseaseintelligencegraph.com`.
   Cloudflare adds the DNS record itself. This makes the bucket public at that address.
5. **Create the Pages project.**
   ```sh
   npx wrangler pages project create disease-intelligence-graph --production-branch main
   ```
   If Cloudflare gives the project a different `pages.dev` name, put that address in `deploy/r2-cors.json`.

Instead of `rclone config` and `wrangler login`, the credentials can be given as environment variables, which keeps
them out of every file. Set them in the shell, never in the repository:

```sh
export CLOUDFLARE_API_TOKEN=...          # needs Pages edit and R2 edit
export CLOUDFLARE_ACCOUNT_ID=<account id>
export RCLONE_CONFIG_R2_TYPE=s3
export RCLONE_CONFIG_R2_PROVIDER=Cloudflare
export RCLONE_CONFIG_R2_REGION=auto
export RCLONE_CONFIG_R2_ENDPOINT=https://<account id>.r2.cloudflarestorage.com
export RCLONE_CONFIG_R2_ACCESS_KEY_ID=...       # from the R2 API token
export RCLONE_CONFIG_R2_SECRET_ACCESS_KEY=...
rclone lsd r2:                           # should list dig-data
```

## The first full run on the build machine

None of this has been run on real data. Run it in order on the machine with `data/` and stop at the first failure.

1. **Get the code and check it.**
   ```sh
   git checkout main && git pull
   make setup          # picks up the DuckDB >= 1.3 requirement
   make test
   ```
2. **Run the science.** The bundle exports the hypothesis fields, so this comes before `make web`.
   ```sh
   make bench
   make v3-hypotheses
   make v3-trajectories
   python -m dig.v3.index
   ```
3. **Build the store.**
   ```sh
   make store
   make kgx-validate
   ```
   Compare `edges` with `edges_shippable` in `data/store/store.json` (the second should be smaller) and read the
   `source_counts` view: every local-only source should have `shippable = false`.
4. **Rebuild and audit the bundle.**
   ```sh
   make web
   make web-audit
   ```
   Read `local_only_filter` in `reports/web_export.json`. If the audit reports anything, do not deploy.
5. **Test the app against the real bundle.**
   ```sh
   cd web && npm run e2e && npm run perf && cd ..
   ```
   Open one gene page in a browser and confirm the Structure tab loads from both AlphaFold DB and RCSB PDB.
6. **Deploy.** Finish the one-time setup above, then:
   ```sh
   bash scripts/deploy_cloudflare.sh check
   make deploy
   ```
7. **Attach the domain and check the site** (see "After the first deploy").
8. **Commit the regenerated reports.** Steps 2 to 5 rewrite files under `reports/` and `predictions/` (including
   `reports/web_performance.json`) and the generated README table. Commit those. Never commit anything under `data/`
   or `web/public/data/`.

To get the site live sooner, steps 1, 4, 6 and 7 are enough. The hypothesis cards then lack the Phase 5 fields until
step 2 has run and the bundle has been rebuilt and uploaded again.

## Each deploy

On the machine with `data/`:

```sh
make web                                # build the data bundle (and a local app build)
bash scripts/deploy_cloudflare.sh check # bundle size and the local-only audit; changes nothing
make deploy                             # upload the bundle to R2, set CORS, build the app, deploy it to Pages
```

`data` and `app` can be run separately (`bash scripts/deploy_cloudflare.sh data`, `... app`). The upload is a sync:
files that are no longer in the bundle are removed from the bucket.

## After the first deploy

1. **Attach the domain.** Workers & Pages → `disease-intelligence-graph` → Custom domains → add
   `diseaseintelligencegraph.com` (and `www` if wanted). Cloudflare adds the DNS records.
2. **Check it.**
   ```sh
   curl -sI -H 'Origin: https://diseaseintelligencegraph.com' https://data.diseaseintelligencegraph.com/meta.json
   ```
   The answer should be `200` with an `access-control-allow-origin` header. Then open the site and load one disease,
   one gene, the Map and Compare.
3. **Check the structure tab** on one gene page: this is the first time it meets the live AlphaFold DB and RCSB PDB.

## Things to know

- Data files keep the same names between builds, so they are served with a ten-minute browser cache. After a new
  upload, a reader may see old data for up to ten minutes. If the data host is cached at Cloudflare's edge, purge the
  cache for `data.diseaseintelligencegraph.com` after an upload.
- If the CORS policy is changed after the host has served traffic, purge the cache for the data host too.
- `web/scripts/perf.mjs` measures the local bundle. The published site fetches data from a second host, so its load
  times are not covered by `reports/web_performance.json`.
- The names are set at the top of `scripts/deploy_cloudflare.sh` and can be overridden with `DIG_DOMAIN`,
  `DIG_DATA_HOST`, `DIG_R2_BUCKET`, `DIG_PAGES_PROJECT` and `DIG_RCLONE_REMOTE`.

## v4: the Intelligence section

Nothing in v4 has been deployed, and nothing here adds a cost. The section is part of the same static app and reads
`data/v4/*.json.gz` from wherever `VITE_DATA_BASE` points.

**Static (default).** On the build machine, after the usual bundle:

```bash
make v4-embeddings     # MONDO diseases with the approved local encoders (CPU)
make v4-similarity     # layers, concordance, atlas
make v4-bench          # reports/v4
make v4-web            # web/public/data/v4, shippable artifacts only
```

`make v4-web` writes `reports/v4/web_export.json` with the files, their sizes and anything it refused. Read the
`refused` list before publishing. `make web-audit` parses the v4 files with the rest of the bundle; run on the v4
files alone (2026-12-18, no other bundle files present) it found no local-only source name, identifier or field. The
v4 files hold MONDO ids, names, categories, neighbour rows and scores, and benchmark tables, and are built from MONDO
and the committed projections only.
If the v4 files are absent, the section shows the usual "not part of this build" message and the rest of the app is
unaffected.

**With a local backend (optional).** Free-text semantic search needs a process that holds a model:

```bash
pip install -e ".[api,embed]"
DIG_API_MODEL=pubmedbert DIG_API_ORIGINS=http://localhost:5173 make v4-api
# in web/.env.local:  VITE_API_BASE=http://localhost:8000
```

The backend is read-only, calls nothing outside the machine and has no authentication. Keep it on localhost.

**Hosted backend.** Not built. It would add a recurring cost and needs decisions on authentication and on who may
query; ask before starting it.

**EmbeddingGemma for Biomedicine.** Layers made with it are refused by `make v4-web` until the publication question in
`sources.yaml` is decided (`docs/embeddinggemma_integration.md`).

## Publishing the app from GitHub (manual)

`.github/workflows/deploy-app.yml` builds `main` against `https://data.diseaseintelligencegraph.com/` and publishes it
to the Pages project. It runs only when started by hand (Actions tab, "Deploy app to Cloudflare Pages", "Run
workflow") and only from `main`. It does not touch the data bucket.

It needs two repository secrets, added once under Settings > Secrets and variables > Actions:
`CLOUDFLARE_API_TOKEN` (a token with Account > Cloudflare Pages > Edit) and `CLOUDFLARE_ACCOUNT_ID`. Never put
either in a file. First run 2026-12-18 (commit `df09735`), successful.
