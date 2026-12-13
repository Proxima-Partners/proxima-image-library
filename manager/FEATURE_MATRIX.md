# Manager feature coverage

December 12, 2026. Every working capability below operates on an isolated synthetic catalog. No production SharePoint adapter is enabled. Local coverage is distinct from live acceptance. Five views retain all implemented capabilities.

| ID | Local implementation | Remaining work before full acceptance |
|---|---|---|
| A01 High-resolution sync | Read-only image intake comparison, dimensions, SHA-256 comparison and retained originals | Source-folder discovery, unmatched derivative reconciliation and real rights/provider context |
| A02 Folder ingest | Selected local test images, duplicate exclusion, read-only scan, explicit approved import, retained originals, durable receipt | Real SharePoint folder adapter; local cancellation is confirmed at an item boundary and untouched files can resume |
| A03 Hero backfill | Scoped preview and generation of standard/hero WebP and PNG, eligibility at 2,560 px, no enlargement | Existing SharePoint rendition paths, recovery and hosted acceptance |
| A04 Purge | Archived/rejected/ingested images may be quarantined after full original and record proof, with checkpoint and reversible restore | Permanent deletion deliberately unavailable until real recovery proof and approved retention |
| A05 Orphan finder | Original digest verification, invalid-original findings, correction queue | Separate remote file inventory, unlisted files, safe registration/relinking of orphan files |
| A06 Bulk re-tagging | Manual and simulated analysis proposals for selected descriptions/tags/categories, missing-only fields, vocabulary validation and exact signed previews | Real provider execution and hosted acceptance |
| A07 Broken thumbnails | Missing-thumbnail diagnosis and scoped regeneration from verified original | Remote broken-reference inventory, automatic relinking and physical file checks |
| A08 Status reset | Selected-record preview and reset to pending review | Remote acceptance and legacy size filter parity |
| A09 CSV export | Category/status/tag/date/correction filters and CSV with legacy metadata fields; formula escaping | Remote list mapping and hosted acceptance |
| A10 Duplicates | SHA-256 exact intake matching, shared perceptual-hash grouping, side-by-side keeper selection, conservative metadata merge and recoverable extras | Real provider/source naming and near-description candidate QA |
| A11 Vocabulary | Approved vocabulary additions/removals, suggestions with image counts, promotion/discard, affected-record checks and re-tagging selected records | Real multi-user suggestion approval and provider-derived suggestions |
| A12 Provider checks | Explicit disconnected status for all four providers, no credentials in UI | Real provider configuration/connectivity checks behind approved access |
| M10 Health snapshot | Complete local catalog scan, original and rendition proof, rights holds, duplicate groups | Independent SharePoint file inventory |
| M11 Integrity scorecard | Shared `build_integrity_scorecard` calculation and displayed report | Live list field mapping and hosted acceptance |
| M12 Aging/drift | Sparse descriptions/tags, unknown ages, aging timestamps and invalid originals/renditions | Real list creation dates and hosted acceptance |
| M13 Correction queue | Scoped correction marker, optional review reset, queue-only filter and explicit resolution preview | Hosted operator attribution |
| M14 Category normalization | Shared canonical category aliases, before/after preview, unknown-category rejection | Source-folder category correction and optional review toggle |
| M15 Recovery | Full synthetic metadata/original checkpoints, list history, actual isolated SQLite/file restoration, checksum/catalog comparison, temporary recovery removal | Accepted production backup storage, retention and restore integration |
| M16 Jobs | Saved health/integrity/aging check sets, on-demand execution, retained summaries, due intervals and Home notification | Hosted inventories and provider checks; no recurring daemon planned |
| M17 Audit | Durable results, maintenance receipts, UTC times, checkpoint references, action/image/date filters and audit CSV | Real verified operator identity and cross-service attribution |
| M18 Safeguards | Configurable batch limit, mandatory preview/confirmation, expiry, version/generation checks, immutable selected bytes, pre-change full checkpoints | Hosted writer ownership and role integration |
| M19 Approvals | Signed exact preview, explicit authorization, expiry, conflicts and idempotent receipts; website-task JSON import with full hash/status/location validation | Requests between authenticated people and second-person policy |

A native Mac window is implemented with installed AppKit/WKWebView. It launches its own loopback Python server, uses an ephemeral web session and stops the server on close. A configuration-only MSAL public-client adapter implements standard interactive delegated sign-in using an in-memory token cache, explicit accepted scopes and an administrator object-ID allowlist. It is disabled in the demonstration. No identity resources were contacted. Real Microsoft sign-in, Graph integration, package signing and a self-contained distributable package remain outstanding.

Local operations cover the expanded filters, vocabulary workflow, keeper merge, correction resolution, due checks, audit export, version-bound task handoff, durable safe-boundary import cancellation and exact simulated metadata regeneration. Full implementation phases 1–4 still require shared authority and integrated browser/client acceptance, target-image validation and actual identity/Graph acceptance before live use. Existing web maintenance remains available. The working local demonstration can exercise the paths above without cloud access or paid resources.
