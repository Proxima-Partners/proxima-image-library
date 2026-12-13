# Continue Image Library simplification in Codex Desktop

December 13, 2026. This is the source checkpoint for the approved implementation. Read this file before starting another implementation or cloud pass.

## Workspaces and branches

Open `/Users/mike-j4c/Projects/proxima-image-library-simplification`, branch `implementation/simplified-library`. The companion Pete worktree is `/Users/mike-j4c/Projects/proxima-pete-library-simplification`, branch `implementation/library-neutral-integration`.

The original Image Library checkout at `/Users/mike-j4c/Projects/proxima-image-library` has unrelated user edits in `.github/copilot-instructions.md` and `.github/instructions/`. Preserve them. The original Pete checkout is also separate. Continue in the implementation worktrees, and check status before editing.

## Product scope

Read [the accepted scope](docs/simplification/README.md), [implementation status](SIMPLIFICATION_STATUS.md), [independent integration review](INTEGRATION_REVIEW.md), and [Manager coverage](manager/FEATURE_MATRIX.md). Staff search/review/downloads, the Mac Manager and provider-neutral Pete are distinct surfaces. SharePoint remains authoritative. Keep Standard/Hero/Original, PNG/WebP, no upscaling, and three Recently Added rows with up to 30 approved items.

## Current state

Latest local certificate continuation: the shared backend now has an explicit certificate mode in source, with matching Pete Graph/meetings support. The password staging attempt was consumed and halted; metadata readback found no replacement. Tenant password-addition restrictions remain enabled. Read the private `/Users/mike-j4c/Documents/ChatGPT/proxima-image-library/certificate-preparation/` packet and `credential-remediation/STAGING_STATUS.md` for current scope/evidence. Do not replay password or binding tools.

The certificate-capable Library runtime source is `8e5414e462067148e73fd03c05c746306cbd1d9b`, source inventory `ccc74511edd0aa81c4b7ba2fc0df075d3df3da1ad016e61966c0d2d70bf04687`, local image `image-library:certificate-candidate-20261213`, image ID `sha256:5c6126da56896930e2ba04057a00cb3c07b10e6532545cd6660f92badd059af7`. It passed 1,439 Linux/amd64 runtime tests, all 21 JavaScript checks, readiness/build identity/authentication-boundary/assets checks and clean SIGTERM shutdown. Runtime checks used no network and ephemeral tmpfs only; no new persistence claim is made. It is unpublished, without a verified registry digest. The earlier corrected image below does not contain certificate support. Pete’s certificate source `44266748a8292467e65dcac230f1ab76399c0ce2` passed the combined exact-lock Linux/x64 checks: 3,340 Jest tests, the additional Node/Python suites, protocol, catalog/snapshot, v8, settings and no-copy checks. Its 167-tool snapshot is unchanged. One conditional Bicep compile test was skipped; no infrastructure source changed. The local web ZIP reproduced byte-for-byte and passed packaged-runtime verification with no network. It remains unpublished; main-branch CI and deployment acceptance are not claimed. See the private certificate packet and public provenance.


The exact previously published image is `proximaimagelibrary.azurecr.io/image-library@sha256:f35b1b4a1270746e0257c6a8946d77cb81baacf043eb4e80b5784f3a703f1bd6`, with source inventory hash `5854d220ffefcd746b474bee0b02b3be17d63a884ede1f18e2cb5191126fbb1f`. Its Linux/amd64 suite passed 1,397 tests, and its staff JavaScript suite passed 6.

The private pilot passed 12 hosted HTTP assertions across accepted startup/restart cycles. It is Stopped with zero replicas and no ingress. Existing identity reuse required no new identity or role grant. Production remains running, and legacy remains stopped. Do not start either pilot or legacy as an automatic resume action.

Two final contract corrections were made before this checkpoint: the library reports the count of deduplicated gallery candidates, and Pete accepts a genuine empty result without a gallery URL. Pete also no longer advertises an unimplemented retrieval instruction. These corrections are newer than the published pilot artifact. Treat that digest as prior evidence, not as a build of the corrected source.

The corrected library source was committed as `188343357dfec538714759624ca65d82f12f8d2b` and built locally as `image-library:simplified-desktop-candidate-20261213`. Its local image ID is `sha256:c0a5827c40499956292dadd0b574aba85eff69295843bb42a87deaa7b9c92d94`; source inventory hash is `eef336b3cedb2ae5a7df3964facf0a69a25114c94f92c55ee4bb06c43dbcfd64`. It passed **1,399 target-runtime tests**, six staff JavaScript tests, readiness/build-identity checks and clean SIGTERM shutdown, with no network for runtime tests/smoke checks. It is **unpublished** and has no verified registry digest. Later documentation commits do not change these runtime inputs. See [provenance](docs/simplification/release-provenance.json).

Pete's feature commit `b1eb61b791cfa6fbf08a3fd43d9e55b4c712209c` is based on main `ccbd9b3601f46765c45ab8ba6571fc008053e4f6` and excludes an unrelated earlier Zoom commit. Its generated catalog changes only the intended article-tool definition. Focused image tests pass 34/34 and the 167-tool catalog snapshot matches. Existing local direct dependencies match the lockfile, but five transitive versions differ; [branch CI](https://github.com/Proxima-Partners/proxima-pete-mcp/actions/runs/49148357252) passed with npm ci and authoritative source validation, providing exact-lock verification. No production Pete deployment occurred. The backend's neutral route must be accepted before deploying its Pete caller.

## Next useful work

Current binding checkpoint: the exact isolated catalog/library and credential-free identities are complete. Both settings-read exceptions and the failed password-staging attempt are consumed. Preserve their receipts, markers and journals. Seven Azure configurations and two local files bind the shared backend; other external/manual consumers and the exposed key remain unresolved. No credential retirement or policy exception is authorized.

The new backend certificate implementation uses explicit mode selection, strict matching inline PEM validation, PS256 assertions, safe errors, bounded requests and guarded cache/refresh. File/list and CLI/startup paths are covered; Pete uses one Graph credential factory in all three constructors. Staff sign-in, Manager delegated identity and the Image Library HTTP caller remain separate. Existing production settings and password credentials are unchanged. Certificate generation/registration/delivery, fresh authentication, consumer migration, grants, hosting, publication and deployment require the next exact approval packet. Do not treat local synthetic proof as live acceptance. New isolated-reader and staff-sign-in credentials, durable gallery state, writer ownership and runtime negative-access checks remain open.

Prepare a concrete isolated staff-sign-in and durable-data pilot so a staff user can search and download approved test images while the Mac is off. Inventory existing approved resources and reuse them where appropriate. Resolve credential readiness before real integrations. Bind SharePoint identities, rights-index publication/write consistency, operating-state durability, writer ownership and rollback before enabling live writes or overlapping workers. Real client certification and signed standalone Mac distribution remain open.

The user approved local implementation, multiple agents, unattended progress, the existing environment, the exact published artifact and one private hosting app. Commit and push of these implementation branches are approved. Additional cloud resources/capacity, identity/permission changes, credentials, real content/data writes, production deployment, DNS, merge/promotion and dedicated-plan retirement retain their separate gates. Do local preparation and produce a concrete reviewable proposal before asking for the next approval. Do not send messages to other people.

## Local evidence and tools

Detailed records are preserved at `/Users/mike-j4c/Documents/Codex/2026-12-12/image-library-azure-review` and `/Users/mike-j4c/Documents/Codex/2026-12-13/image-library-hosted-pilot-review`. The latter contains `hosted-pilot-results.md`, `hosted-pilot-acceptance.json`, the execution journal and the exact private-pilot tools. These are completed execution records, not standing permission to replay cloud operations.

The corrected local build's complete receipt, build log, runtime smoke and private Desktop checkpoint are in `/Users/mike-j4c/Documents/Codex/2026-12-13/image-library-desktop-handoff`. The repository is public; full operational evidence stays in those local review folders. The source and concise handoff are committed on implementation branches, with no merge or deployment implied.

The native review package is `Image Library Manager Review.app` in the December12 review folder. It bundles hashed source, still uses the existing Python environment and is unsigned. It is a prior review package, not a standalone distribution. Do not commit app bundles, secrets, databases, private execution logs or virtual environments.

Use the installed pinned local Azure container lane. Do not add tools, base images, volumes/caches, cloud resources or paid capacity without their required approval. For local visual QA use desktop @Browser; its isolated profile may not be signed in. The previous host was unavailable and Edge was used as a fallback. No browser activity is open at this handoff.

Resume prompt: "Read CODEX_DESKTOP_HANDOFF.md, verify both implementation branches and current Azure state read-only, then prepare the isolated staff-sign-in and durable-data pilot. Preserve existing approvals and do not deploy or write live data without the required scope. Use independent agents for review."
