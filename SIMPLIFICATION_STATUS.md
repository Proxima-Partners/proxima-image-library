# Image Library local implementation

December 12, 2026. Mike approved local phases 1–4 after reviewing the implementation plan, independent UX audit and wireframes. This branch contains the candidate and synthetic acceptance work. Mike subsequently approved the new environment, image publication and temporary repository access. The exact tested artifact is published, and the original permission condition has been restored. On December 13, the candidate was deployed to the approved private hosting pilot, tested and left Stopped. Production routing is unchanged.

The isolated Image Library branch is `implementation/simplified-library`, based on `a6cb26a2a7b0ee9552699ce31653aa02ac4b6ad0`. The isolated Pete branch is `implementation/library-neutral-integration`, based on `f6db4261`. Existing dirty work in the original checkout was preserved. The deployed build and prior performance candidate were documented in the December 12 review. They were not freshly read from Azure during this implementation.

**Implemented staff behavior**

- Separate Standard, eligible Hero and Original choices. Standard and Hero offer WebP and PNG. Original retains its source format. The selected dimensions, available size and download label update together. Unknown converted sizes are disclosed.
- The detail panel discards late responses for a previously opened image. Search preserves its query through startup and distinguishes loading, failure and no results. Approved labels are consistent.
- Recently Added now has three rows and retains up to 30 approved images in newest-first order, as Mike requested during implementation.
- Upload retains distinct files with identical names. Skipped, failed and uncertain outcomes are accounted for. Review prevents competing decisions and checks current status and a record hash before saving. SharePoint writes use a fresh item ETag.
- Review counts refresh on navigation, visibility changes and completed actions. Routine web bulk approval and deletion controls have moved out of the staff interface. Existing maintenance functions remain available pending replacement acceptance.

**Implemented administration**

The Manager has a native Mac window using installed AppKit and WebKit. Its Home, Import, Library, Health and Activity & recovery views run against an isolated catalog. Each change requires a preview of the selected records and an explicit action. The service rejects stale previews and retains receipts and recovery checkpoints. Imports now commit one item and its receipt at a time, confirm cancellation at a safe boundary, and resume remaining items after reopening. Missing-only metadata generation uses an injected simulated provider and signs the exact proposed output before applying it.

Read-only scans compare originals and duplicate candidates. Local processing, metadata, vocabulary, moderation, rights review, integrity checks, recoverable quarantine and detached recovery are implemented. The detailed mapping is in [the Manager coverage matrix](manager/FEATURE_MATRIX.md). That matrix distinguishes synthetic acceptance from missing live integrations.

The shared synthetic catalog adapter lets web, Manager and two MCP client fixtures see the same IDs and versions. It materializes replaceable renditions from verified originals. Fresh permissions prevent delivery after a review or rights change. This SQLite catalog is for local acceptance only. SharePoint remains the production authority.

Recorded rights are checked afresh before browser, MCP and gallery delivery. Expiry, restrictions, missing verification and revoked rights deny access. Rights-managed responses avoid reusable CDN redirects and caching. The new candidate holds unknown rights by default. Legacy compatibility requires the explicit `ALLOW_LEGACY_UNVERIFIED_DELIVERY` setting and a reviewed migration decision. A bounded reverse index replaces the previous full sidecar scan. Each hosted delivery reads the index, its matched metadata and current bound catalog records. Generation-bound identity indexes do not require hourly renewal while the Mac is off. Permissions are never cached in that index. Local tests cannot establish actual hosted cost or latency.

**Implemented Pete behavior**

The Pete tool names, schemas and scopes remain stable. Article preparation uses neutral routes and supplies a populated gallery link. The old catalog article tool returns the exact-selection approval workflow. It no longer repeats a search and catalogs fresh results from a boolean confirmation.

Gallery picks have stable identities, durable state, version-bound approvals and individual receipts. Saving picks creates no images. Unknown outcomes cannot be replayed. Retry is limited to confirmed failures. Gallery expiry, reopening and internal-image delivery have separate authorization checks. Live stock acquisition stays held while the replacement writer awaits acceptance.

Image analysis has a common adapter interface, independent model configuration and manual mode. Two simulated providers are tested. No new paid provider has been enabled. A configuration-only Microsoft public-client adapter follows [MSAL's interactive sign-in guidance](https://learn.microsoft.com/en-us/entra/msal/python/getting-started/acquiring-tokens). It uses memory-only tokens and remains disabled in the demonstration.

**Independent verification**

The work used three parallel implementation lanes and independent review. Relevant tests exercise version conflicts, interrupted operations, two clients, byte-for-byte rendition identity, no enlargement, original preservation and recovery. The Linux test stage has no network access. Native visual QA uses synthetic records only.

The native window was opened and its workflow exercised through the Mac accessibility interface. Closing it stopped its owned Python server. Edge was used for local visual QA because the desktop browser host was unavailable. The original virtual-environment path handling defect in the launcher was corrected and regression tested.

**Remaining acceptance**

Mike subsequently approved a new Azure environment. `image-library-pilot-env` in `PP-Resources`, West US 2, is verified `Succeeded`, with only the Consumption workload profile. Its console and system logs and metrics use the existing telemetry workspace. The separately approved private app `image-library-simplified-pilot` now exists and is Stopped with zero replicas. The production `pp-image-library` App Service is Running and legacy `PP-App-Serv` remains Stopped. Environment evidence is in the external review folder's `environment-provisioning.json`, `environment-monitoring.json` and `environment-acceptance.json`; the December 13 hosted acceptance receipt records the later app creation.

Real delegated sign-in, SharePoint identity and file inventories, hosted state and writer control, licensed provider execution, two real MCP clients, signed distribution and the Container Apps experiment require their specific pilot configuration and acceptance. None of these are established by passing local fixtures. The new Mac review package embeds a hashed source snapshot and no longer loads mutable checkout code. It still requires the approved Python environment. A signed package with its own runtime remains outstanding.

The existing production image remains the release reference. The stopped legacy app is excluded from rollback. A production switch, credential rotation, additional identity/resources or paid capacity beyond the approved private pilot, and dedicated-plan retirement retain their separate gates. The $15–30 infrastructure goal remains unproven until hosted usage and a full billing period are measured.

Local artifact identities and source hashes are recorded in the external review folder. A local Docker image ID is not a registry digest. Review all unresolved items before proposing a hosted write test or migration.

The verified published reference is `proximaimagelibrary.azurecr.io/image-library@sha256:f35b1b4a1270746e0257c6a8946d77cb81baacf043eb4e80b5784f3a703f1bd6`. Independent registry readback verified the OCI index, Linux/amd64 platform manifest, source hash and filesystem layers. The external `published-release-receipt.json` binds this publication to the 1,397-test local build and six staff JavaScript tests. No rebuild, app deployment or routing change occurred.

December 13: Mike approved one private Container App. `image-library-simplified-pilot` was created using the existing approved `id-image-library-build` identity for platform image pull with lifecycle None. No identity or role grant was added. Twelve hosted HTTP assertions passed across accepted startup/restart cycles, and final Stopped/zero-replica state was independently verified. Production remains Running and legacy remains Stopped. The completed report is `/Users/mike-j4c/Documents/Codex/2026-12-13/image-library-hosted-pilot-review/hosted-pilot-results.md`. Real staff sign-in, catalog/image delivery and durable state remain to be accepted; production costs and routing are unchanged.

Desktop checkpoint: before committing, contract review corrected the library's deduplicated shortlist count and Pete's empty-gallery handling. The corrected library source commit `188343357dfec538714759624ca65d82f12f8d2b` passed 1,399 target-runtime tests, six staff JavaScript tests and exact-image startup/shutdown checks. Its separately tagged local candidate is unpublished; the published private-pilot digest above remains prior evidence. Pete's isolated feature commit is rebased on current main, its focused tests and exact-lock branch CI passed, and the unrelated Zoom base commit is excluded. Continue from [CODEX_DESKTOP_HANDOFF.md](CODEX_DESKTOP_HANDOFF.md).

December 13 binding execution: the separately approved nonsecret lookup and exact empty-resource/credential-free identity setup are complete. Read [the accepted binding checkpoint](docs/simplification/staff-pilot-preparation.md). Two empty structures and restricted pilot identities/read grants are metadata-verified; no credentials, fixture content, runtime delivery or hosting activation is accepted. Shared credential key/consumer mapping and secure replacement delivery remain outstanding. Runtime source is unchanged, the corrected local candidate remains unpublished, and final readback confirms the pilot stopped with zero replicas.


Later December 13 certificate continuation: the shared Graph backend now supports an explicit certificate mode, preserving default legacy configuration. This supersedes the earlier runtime-unchanged checkpoint. Both Library file/list clients, CLI/runtime validation, and all three Pete Graph constructors are covered. Actual PS256 signatures, matching certificate/key validation, expiry during cached/in-flight requests, redirect rejection, safe failures and mode-aware readiness are tested. The new unpublished Library image passed 1,439 target-runtime tests, 21 JavaScript checks and offline startup/identity/auth/assets/shutdown checks. [Certificate setup](docs/SHAREPOINT_CERTIFICATE_AUTH.md) and [provenance](docs/simplification/release-provenance.json) describe source preparation only. The private password attempt halted and is consumed; default tenant password restrictions remain enabled. No live certificate, consumer, role, policy, routing or deployment change is implied. Follow the private certificate-preparation packet before requesting any next live action.


December 13 certificate execution checkpoint: the subsequently approved one-time certificate delivery/public-registration succeeded, but its one OAuth verification returned401. It halted and is unaccepted. Existing four passwords, tenant policy and vault boundary are preserved; no consumer/permission/hosting/deployment change followed. All execution records remain private, with the current state at `certificate-preparation/CERTIFICATE_STATUS.md` in the review workspace. Preserve the consumed attempt; do not retry or clean up automatically. Source and local artifact qualification remain valid; live credential acceptance and coordinated migration remain open.
