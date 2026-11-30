# Beary Cute — automatic image optimization kit

This small package contains **code, configuration, tests and instructions only**. There are no product image libraries, catalogue exports, credentials or website deployment files.

Prepared 30 November 2026. Nothing has been installed on GitHub or deployed to Cloudflare by preparing this kit. Use a **new, separate public repository**. Do not install it in `HoneyMinyard/TBC-Images-Dump`.

## What happens after setup

Your daily work remains exactly:

1. Upload original product photos to your existing GitHub image repository.
2. Paste their URLs into Google Sheets SKU Master.
3. The website displays them, with original-image fallback until optimized images are ready.

An hourly job reads the public catalogue, discovers its image URLs, and creates separate **lossless WebP** images at longest edges of 320, 640 and 1,280 pixels, without upscaling or cropping. It updates an image manifest automatically. Your deployed Phase 1 website already knows how to consume that manifest; no per-product website redeployment or manual manifest work is needed.

The job does not read private Sheets tabs or authenticate to Google. It never changes stock, invoices, orders, variants, product grouping, enquiry messages, typography, animation or website design. No original image or Sheet URL is modified.

New image optimization is eventual: normally the next hourly run, then browser manifest refresh/cache propagation. GitHub schedules can be delayed. The bounded job attempts at most 48 sources per run; a large initial catalogue takes several runs. Existing originals remain the fallback throughout.

## Package contents

| File | Purpose |
|---|---|
| `.github/workflows/optimize-images.yml` | Hourly job and manually selected maintenance modes |
| `encoder.py` | Existing Phase 1 normalization, color handling and lossless image encoder |
| `sync_images.py` | Discovery, incremental updates, monitoring, safe retirement, cleanup and portable export |
| `config.json` | Public catalogue address, budgets and retention settings |
| `requirements.txt` | Pinned Pillow dependency; other modules use Python's standard library |
| `tests/test_automation.py` | Automated image, failure, budget, cleanup and compatibility tests |
| `.gitignore` | Keeps credentials, snapshots and local environments out of commits |
| `README.md` | Setup, verification, recovery and migration instructions |

The repository creates these folders later; they are deliberately absent from this download:

- `public/images/`: generated images with source-content hashes in their filenames.
- `public/manifest.json`: source URL → relative image paths, dimensions, encoding and checksums. Compatible version-1 schema for Phase 1.
- `public/health.json`: aggregate counters, storage sizes, warning labels and opaque failed-source IDs.
- `control/state.json`: public image URLs, ETags, timestamps and lifecycle bookkeeping. Not needed by the browser.
- `control/cleanup-plan.json`: exact eligible derivative paths from a maintenance preview/apply run.

All generated metadata is image metadata, not a replacement product catalogue. Product records, costs, customer data, invoices, orders and Google credentials are never written to these files.

## Beginner-friendly setup

### Step 1 — download and extract

Download `Beary-Cute-Image-Automation-Kit.zip` and choose **Extract All** on your computer. You should see the files listed above.

The `.github` folder may be hidden by your file manager. It is essential: that folder holds the automatic workflow. Do not upload the ZIP itself to GitHub; upload its extracted contents.

### Step 2 — create a separate public repository

1. Sign in to the GitHub account that will own the derived images.
2. Click **+ → New repository**.
3. Choose a name such as `beary-cute-image-derivatives`.
4. Select **Public**. This workflow intentionally skips private repositories, because public standard runners are the proposed free arrangement.
5. Initialize with a README if GitHub requires an initial file for web uploads, then create the repository.

This creates a place for optimized copies. Leave `TBC-Images-Dump` alone. The workflow and script also guard against being installed in that originals repository.

### Step 3 — upload the code

1. Open the new repository's **Code** tab.
2. Choose **Add file → Upload files**.
3. Upload the extracted code, config, dependency file, tests folder and README to the repository root. Do not put everything inside an extra `image-automation-kit` folder.
4. Commit the upload to the default branch, preferably named `main`.
5. Confirm the repository includes `.github/workflows/optimize-images.yml` and `tests/test_automation.py` at those exact paths.

If your browser upload omitted the hidden `.github` folder, use **Add file → Create new file**, name it exactly `.github/workflows/optimize-images.yml`, and paste the YAML from the extracted file. Commit it. This is a one-time setup step, not a recurring product task.

### Step 4 — check the catalogue address

Open `config.json`. Its default is:

```text
https://thebearycuteph.pages.dev/api/catalog
```

This is the public image-reference source; it must be a working catalogue endpoint. If your working Preview uses a different hostname and you want to use that instead, change **both** `catalogue_url` and its hostname in `catalogue_hosts` once. Keep the path `/api/catalog`. Use only a public HTTPS endpoint, without credentials, tokens, query strings or redirects.

Do not paste a Google Sheets link or service-account JSON here. Your Google secret stays in Cloudflare.

### Step 5 — enable the workflow's write permission

1. In the new repository, open **Settings → Actions → General**.
2. Allow GitHub Actions if your account requires it.
3. Under **Workflow permissions**, permit **Read and write permissions**, if your account exposes that setting and it is required for the job to commit generated files. Save.
4. The YAML job requests only `contents: write` in this **new derivative repository**. It uses GitHub's automatically provided `GITHUB_TOKEN`; you do not create or paste a personal access token.

Branch protection or organization policy may prevent direct automated commits. If so, use a dedicated repository whose default branch permits this workflow's generated commits; do not disable protections on the originals repository. No approval-to-create-pull-requests permission is needed.

### Step 6 — run it once

1. Open the new repository's **Actions** tab.
2. Select **Optimize product images**.
3. Click **Run workflow** on the default branch.
4. Leave `mode` as **sync** and leave `confirm_delete` **unchecked**.
5. Wait for the run to finish. Open the run's summary to see counts.
6. Confirm `public/manifest.json` and `public/images/` now exist in the repository.

The initial job generates up to 48 source images, subject to time and byte budgets. With 243 images, plan for at least six successful runs, potentially more if downloads are slow or a budget is reached. You may wait for the schedule; repeatedly clicking Run workflow is not needed.

A red run may mean a safe storage/time pause or a failed image, not a broken storefront. Retained successful files can still be committed before the run is marked red. Read the summary and recovery section below.

### Step 7 — connect the manifest to Cloudflare Preview

After the first successful generation:

1. Open the new repository's `public/manifest.json` and click **Raw**.
2. Copy that Raw URL. It should use `https://raw.githubusercontent.com/` and end with `/manifest.json`.
3. Open **the Cloudflare Preview environment**, not production.
4. Add the public environment variable `PRODUCT_IMAGE_MANIFEST_URL` with that Raw URL. It is not a secret and must contain no token or query string.
5. Keep `GOOGLE_SERVICE_ACCOUNT_JSON` encrypted and unchanged. Do not copy it to GitHub.
6. Activate this Preview configuration with a new **Preview** deployment if Cloudflare requires one. This is a one-time connection step. Adding new products afterward does not require redeploying the site.
7. Reload Preview, then open `/api/image-config` on that same Preview hostname. Its `manifestUrl` should match the copied public Raw URL.

Example URL shape only — replace the account/repository/branch with your actual values:

```text
https://raw.githubusercontent.com/YOUR-ACCOUNT/beary-cute-image-derivatives/refs/heads/main/public/manifest.json
```

Do not use GitHub's normal `blob` page URL here. Keep production untouched until you separately approve connecting it.

### Step 8 — verify the complete daily workflow

1. Add a normal new photo to the originals repository and use its URL for a product in SKU Master, just as usual.
2. Confirm the product displays through the existing original fallback before optimization.
3. After a successful scheduled job, confirm the new source appears in `public/manifest.json`.
4. Reload Preview or allow its manifest refresh interval/cache propagation. Verify the product still looks right and the image request uses a generated `.webp` path.
5. Confirm inventory, size selection, cart and enquiry remain correct.

Do not deliberately replace a real customer's product photo for testing. For a replacement check, use a dedicated test image and later replace its bytes at the same test URL; the next eligible daily check should produce a new content-hash filename.

### Step 9 — turn on failure notifications

In GitHub account notification settings, enable email/web notifications for failed Actions workflows in this repository. This kit does not send external emails itself or create issues. Its job summary, annotations and `health.json` provide the report; GitHub delivers notifications according to your settings.

## Incremental operation and failure recovery

- **New source URL:** prioritized ahead of existing ones.
- **Unchanged source:** conditional ETag/Last-Modified checks around once a day; HTTP 304 reuses files. An identical response body also reuses files even if its ETag changed. There is no routine re-encoding of the whole catalogue.
- **Replaced bytes at the same URL:** SHA256 changes, so a complete new three-size set is staged and then published under new filenames. Existing filenames are not silently overwritten with different photos.
- **Missing/corrupt derivative:** checksums and file existence detect it; a later sync rebuilds it from the original.
- **Transient download error:** up to three attempts with bounded waits; persistent failures retain previous successes. Attempt ordering prevents broken URLs from starving later new images.
- **API outage, malformed/empty catalogue or unsupported-only image list:** stop safely without clearing the published manifest. A sudden drop of more than 50% of supported URLs also blocks retirement/deletion, though new-image generation can continue.
- **Run stops:** the next normal sync resumes from committed state. Never delete the manifest or state merely to rerun. If a job times out before committing, that job's uncommitted work is discarded and retried; the published images stay intact.
- **Manifest or image propagation delay:** originals remain fallback. Old valid derivatives may remain visible during replacement detection, budget pauses or recovery; replacement optimization is not instantaneous.

Errors are reported without raw upstream bodies, exception details, Google credentials or private spreadsheet rows. The failed source IDs are opaque hashes. To investigate a particular source, inspect image-only `control/state.json` entries with `lastStatus: failed`. Do not post credentials in an issue or screenshot.

If a job is red:

| Warning/problem | What to do |
|---|---|
| Catalogue unavailable | Check the configured public `/api/catalog`, then rerun **sync** once the site recovers |
| Some failed photos | Check the corresponding public original paths/files; correct the original workflow entry only if it is actually wrong, then let sync retry |
| `generation_paused_run_time_budget` / byte budget | Keep the bounds; another scheduled run can continue. For a photo that cannot fit a run's byte limit, inspect its dimensions/profile rather than repeatedly rerunning |
| Image storage warning | Review the counts and obsolete-file cleanup plan before capacity is exhausted |
| Generation paused for storage/history | Keep originals available; review safe cleanup or migrate derivatives. Deleting current files does not shrink Git history |
| Permission/push failure | Check the new repository's Actions write permission and branch policy. The next run starts from the published branch |
| Malformed manifest/control state | Stop the workflow and restore the last good versions using GitHub history; do not replace them with empty files |
| Schedule unexpectedly stopped | Check Actions; GitHub can disable schedules after 60 days of repository inactivity. Re-enable and run sync |

## Storage monitoring and limits

This uses standard `ubuntu-latest` runners in a **public** repository. No paid runner, image subscription, LFS, Actions artifact storage, Cloudflare Images, R2 account or external scheduler is configured. The job refuses the originals repository and skips private repositories.

Default safeguards in `config.json`:

| Safeguard | Default |
|---|---:|
| Sources attempted per run | 48 |
| Download attempts per source | 3 |
| Soft runtime budget | 15 minutes, with margin before the 40-minute job timeout |
| Newly generated bytes per run | 128 MiB |
| Image working-tree warning / stop | 600 / 750 MiB |
| Full local Git history warning / stop | 700 / 900 MiB |
| Maximum derivative files | 5,000 |
| Original download / decoded-pixel bounds | 20 MiB / 24 million pixels |

Checks include staged/projected new image bytes before files enter the manifest. Images are staged outside the repository and published only when the set is complete and fits the budget. The workflow fetches full Git history so history monitoring is meaningful; the reported Git size is local on-disk size, not an exact GitHub billing/storage meter.

The Phase 1 audit's existing 243-source three-tier library was about 521 MB total. It fits the default image budget, but replacements and growth consume more storage. Git history keeps older versions even after files are removed. The system pauses rather than buying capacity. At sustained growth, occasional maintenance or provider migration is necessary; no free service offers guaranteed unlimited capacity or availability.

The hourly schedule is best effort. GitHub's platform policies/limits/fair use still apply. This package bounds its work and introduces no paid dependencies; it cannot guarantee that GitHub will host arbitrarily large traffic/storage forever.

## Safe obsolete-image management

Scheduled runs **never permanently delete an image**.

1. A source absent from healthy catalogue scans stays in the active manifest for at least **30 days** and at least **three successful scans**.
2. After that, its manifest entry is retired. Its files remain at their existing URLs, so cached manifests are not immediately broken. Reactivation restores the entry automatically and rebuilds a file if necessary.
3. Files no longer referenced by any active entry are marked as quarantined. Files shared by another active image URL stay protected.
4. A later, explicitly confirmed deletion can remove eligible derivatives only after another **30-day grace period**. Old replaced versions get their own 30-day orphan grace period. A fresh healthy scan is required, and a suspicious catalogue drop blocks deletion.
5. Only filenames matching the generator's content-hashed WebP format inside this repository's `public/images/` can be removed. Original GitHub photos, unrelated files, active derivatives and paths outside that directory are excluded.

To review without deleting:

- **Actions → Optimize product images → Run workflow → mode: cleanup-plan**.
- Leave the confirmation checkbox unchecked.
- Review the exact paths in `control/cleanup-plan.json`. This mode updates sync bookkeeping but deletes no files.

To delete after review:

- Run again with **mode: cleanup-apply**, and explicitly check **confirm_delete**.
- The job performs a fresh scan and recomputes eligibility; the saved plan is not blindly trusted.
- It commits the safe deletions only in the separate derivative repository.

These modes are code prepared for your use; neither has been run against any remote repository. Default sync requires no cleanup clicks for daily product management. Physical storage reclamation is occasional, separately approved maintenance.

**Important:** deleting a file from the current branch does not remove its historical Git objects. This kit deliberately does not rewrite Git history or force-push. If history grows near its budget, export active images and move to a fresh derivative repository/provider while retaining the old location during a transition.

## Moving derived images to another storage provider

The manifest uses **relative image paths** and the original-source URLs as stable keys. The output is ordinary static files, with no database or provider-specific image-delivery API.

A developer can export a verified current set locally:

```sh
python sync_images.py --mode export --export-to exports/current-images
```

The destination must be new. Export validates checksums, copies only actively referenced images and writes the manifest last. Failed exports do not publish a partial target. It includes no private records or Google credentials.

Then, as a separately approved migration:

1. Serve that manifest and its `images/` folder from the **same new origin**, preserving relative paths and allowing browser cross-origin reads of the manifest.
2. Confirm old and new images are identical and all referenced files work. Keep old hosting available through the transition.
3. Change the website manifest configuration once; SKU Master URLs do not need changing.
4. **Current Phase 1 explicitly accepts Raw GitHub manifest URLs only.** Moving to another GitHub derivative repository can use the same accepted host. Moving to a different provider requires one reviewed allowlist update in the website Worker and manifest loader before switching the URL. That adapter change is not part of this kit and has not been deployed.
5. Connect the same generation logic's output directory to the new provider's separately reviewed publishing mechanism. This kit exports files; it does not automatically open an account, upload to a paid provider or configure credentials.

Choose a provider/usage limit that remains free at your actual volume. A future move of the **original** image library is a different migration: it requires a reviewed source-URL adapter/allowlist update. The present generator intentionally supports only the existing originals repository/main branch; this does not alter today's Sheet URLs.

## Optional local commands

Python 3.12:

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python sync_images.py
python sync_images.py --mode cleanup-plan
python sync_images.py --mode export --export-to exports/current-images
```

`cleanup-apply` is intentionally not shown as a casual copy/paste command. Use the reviewed workflow confirmation flow. No Google or Cloudflare secret is needed to run the generator.

Exit codes: 0 = complete; 2 = retained partial successes/warning/safe pause (workflow publishes those, then marks attention needed); 1 = fatal safe stop (workflow does not publish the run). The manifest remains version 1 for compatibility. `control/state.json` is version 2 and is local generation bookkeeping, not browser configuration.

## Validation and what remains untested

The supplied automated suite runs with pinned Pillow 12.1.0 and tests discovery, replacement, unchanged-source reuse, image dimensions/transparency/ICC preservation, missing/corrupt-file repair, retries, bounded-run fairness, storage/time limits, safe retirement/reactivation, dry-run/confirmed cleanup, protection of active shared files, suspicious catalogue drops, export integrity, URL/path/symlink checks, manifest contract and workflow guards. Fixtures are created in temporary directories; no large images are bundled.

The actual GitHub workflow has not been installed/run remotely. Account permissions, push behavior, cron delivery, notification preferences, Cloudflare Preview environment activation and full end-to-end browser use of this new repository remain setup checks. Your existing website/Google Sheets functionality has not been modified.

Current primary references, checked 30 November 2026:

- [GitHub Actions billing](https://docs.github.com/en/actions/concepts/billing-and-usage): standard public-repository runners are free; private/larger-runner arrangements differ.
- [Large files and repository health](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github): repository size guidance, file limits, and why deleting current files does not erase history.
- [Scheduled workflow behavior](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule): delays and public-repository inactivity behavior.
