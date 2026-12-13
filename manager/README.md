# Image Library Manager local implementation

This local demonstration implements the five destinations agreed in the December 12 UX review. It has a separate synthetic catalog and never imports the hosted application's config, dotenv files or credentials. It has no Graph or stock/model provider connection. Every page identifies the demonstration mode.

## Run and package

From the simplification checkout, use the existing approved Python environment.

```sh
/Users/mike-j4c/Projects/proxima-image-library/.venv/bin/python scripts/run_manager.py --state-dir /tmp/proxima-manager-demo --port 5099
```

Open `http://127.0.0.1:5099`. Stop with Control-C. The state directory contains synthetic original bytes, catalog, signing key, job ledger and checkpoints in a SQLite database. Choose an isolated directory. Remove it after review to discard demo data. Do not point it at production or a folder containing real application state.

Build a local unsigned Mac launcher using the installed Swift compiler and system AppKit/WebKit frameworks.

```sh
/Users/mike-j4c/Projects/proxima-image-library/.venv/bin/python scripts/package_manager.py --output '/tmp/Image Library Manager Demo.app' --state-dir /tmp/proxima-manager-demo
```

Launch the resulting app in Finder. It opens a dedicated Mac window with a private WebKit session, starts a loopback-only Python child server and stops that server when the last window closes or the app quits. Local file selection and downloads use native Open and Save panels. Navigation is restricted to that child server. The package copies an allowlisted source snapshot into Resources/application and records every copied file hash in Resources/source-manifest.json. Moving or editing the original checkout does not change the packaged source. It preserves the existing virtual environment path and still requires that Python installation. It does not embed secrets or load dotenv files. Package signing and a self-contained distributable runtime remain outstanding. Compiler module caches are temporary and removed after packaging.

The latest verified native review package is `/Users/mike-j4c/Documents/Codex/2026-12-12/image-library-azure-review/Image Library Manager Review.app`. Package verification and latest test results are reported in the unattended handoff.

## Working demonstration

- **Home** summarizes catalog and paused jobs.
- **Import** scans a generated demo intake or selected local test images. It displays exact duplicates side by side and excludes them. A scan performs no database, file, counter or history mutation. It preserves all selected originals. SHA-256 duplicate comparison is implemented. Health also computes perceptual hash candidates with the existing duplicate grouping helper. Candidates require human comparison; a scoped keeper merge retains both originals through the recovery store.
- **Preview selected changes** binds the exact selected bytes, catalog generation and 15-minute expiry to a signed approval. The administrator separately clicks Import to execute it. New images enter pending review and require usage-rights review.
- **Library** shows separate image review and usage rights, supports version-checked approval, return to pending and archiving, and provides category/status/tag/date/correction filters with a full metadata CSV export. Scoped actions cover bulk tags, descriptions, moderation, category normalization, correction resolution, rights evidence, image renditions and thumbnails. Review approval does not grant rights. CSV formulas are escaped.
- **Health** checks synthetic original bytes against recorded fingerprints and shows rights holds. Unknown-age, missing-thumbnail and malformed-rendition findings link to the selected record. Checks can be run on demand and their results retained.
- **Activity & recovery** shows each completed item and pending count, reconciles saved outcomes, resumes remaining work and creates checkpoints containing synthetic records and original bytes. Recovery materializes original files and a separate SQLite catalog, compares restored checksums and records, and removes the temporary recovery after verification. It is an isolated rehearsal, not an accepted production restore path.

Import jobs atomically record both catalog mutations and their receipts. Repeating an approved request returns the existing job. The service's bounded `pause_after` hook allows tests to pause between items and reopen state in a new Manager instance. Browser disconnects do not reissue requests automatically. Check outcome before retrying an uncertain result.

## Remaining integration

The [feature matrix](FEATURE_MATRIX.md) records local implementation and gaps for every A01–A12 and M10–M19 function. Local operations include generation of PNG/WebP and eligible hero renditions, bulk metadata and status changes, rights evidence, category normalization, vocabulary additions, correction queue, signed approvals, reversible quarantine and proof-checked restore. Real Graph/ETag integration, remote inventories, provider diagnostics, real provider/source candidate QA, paid/provider analysis execution, another user's approval and permanent removal remain outstanding. Vocabulary additions, removals, suggestions and promotion/discard use the same exact previews. Local check sets, due notices, audit filters/export and canonical website-task JSON import are implemented. No web maintenance route has been removed. Loopback and CSRF protections apply to synthetic operations; live administrator identity has not been accepted.

`manager/identity.py` uses Microsoft's standard [MSAL interactive public-client flow](https://learn.microsoft.com/en-us/entra/msal/python/getting-started/acquiring-tokens), which handles loopback return and PKCE. It constructs a client only after an explicit enabled sign-in action with tenant/client IDs, approved delegated Graph scopes and an administrator object-ID allowlist. Token caching stays in memory, sign-out clears access, and returned UI profile data excludes tokens. This adapter is not connected to a live-mode UI. Tests inject fake MSAL clients, so no identity discovery, browser sign-in or Graph request occurs.

Use the existing shared domain rules when replacing the demo adapter. Keep the five-view UI and catalog identity stable. Require accepted version checks, audit, writer ownership and real recovery before enabling a live mutation. The current code deliberately exposes no live mode switch.

## Validation

```sh
/Users/mike-j4c/Projects/proxima-image-library/.venv/bin/python -m pytest tests/test_manager*.py -q
```

Tests cover zero-write scans, original retention, same-name images, exact approval, stale/expired approval, explicit confirmation, resume after reopening, repeated request reconciliation, review conflicts, CSV formula handling, detached recovery, loopback restrictions, CSRF, cross-origin rejection and the full API import/recovery workflow. Browser accessibility and real Microsoft sign-in require further acceptance.

Import execution commits each original and its receipt together. A process crash rolls back the current item and preserves earlier receipts. A stop request becomes `cancel-requested` while the current item finishes and `cancelled` only at the confirmed boundary. Resuming processes untouched files and never repeats a saved item. A renewable ownership lease prevents overlapping runners and allows recovery after an expired process. An old runner verifies ownership before each new write. Activity polls only while a job is queued, running or stopping and stops after a bounded period. The UI never equates a lost response with a confirmed failure.

The Library filter dates use UTC calendar days, inclusive of the ending date. Unknown creation dates do not satisfy a date filter. Vocabulary removal requires selecting every image using the removed tags. Duplicate merge keeps the explicitly chosen original, combines descriptions/tags conservatively, and holds conflicting rights for review. Other originals remain in a proof-checked recovery envelope.

Task import accepts the staff website's `schema_version: 1`, `type: image-library-task` payload as well as local demo tasks. It validates full catalog hash, status and path through the shared synthetic catalog projection before mapping to the local integer version. Changed references are excluded from the usable selection and retain their original source hashes. Importing or resolving a task never changes images. New change previews are always required before execution.

Metadata regeneration uses an injected offline `complete()` adapter. The default adapter explicitly produces simulated descriptions; it never constructs a paid client, reads provider credentials or sends network requests. Select descriptions, tags and/or categories and optionally fill only missing values. Generated categories and tags must belong to the shared approved lists. The exact output is displayed in a signed preview before applying. A provider failure, unknown tag, changed record or expired preview prevents writes.
