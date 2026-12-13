# Continue Image Library simplification in Codex Desktop

December 13, 2026. This is the source checkpoint for the approved implementation. Read this file before starting another implementation or cloud pass.

## Workspaces and branches

Open `/Users/mike-j4c/Projects/proxima-image-library-simplification`, branch `implementation/simplified-library`. The companion Pete worktree is `/Users/mike-j4c/Projects/proxima-pete-library-simplification`, branch `implementation/library-neutral-integration`.

The original Image Library checkout at `/Users/mike-j4c/Projects/proxima-image-library` has unrelated user edits in `.github/copilot-instructions.md` and `.github/instructions/`. Preserve them. The original Pete checkout is also separate. Continue in the implementation worktrees, and check status before editing.

## Product scope

Read [the accepted scope](docs/simplification/README.md), [implementation status](SIMPLIFICATION_STATUS.md), [independent integration review](INTEGRATION_REVIEW.md), and [Manager coverage](manager/FEATURE_MATRIX.md). Staff search/review/downloads, the Mac Manager and provider-neutral Pete are distinct surfaces. SharePoint remains authoritative. Keep Standard/Hero/Original, PNG/WebP, no upscaling, and three Recently Added rows with up to 30 approved items.

## Current state

The exact previously published image is `proximaimagelibrary.azurecr.io/image-library@sha256:f35b1b4a1270746e0257c6a8946d77cb81baacf043eb4e80b5784f3a703f1bd6`, with source inventory hash `5854d220ffefcd746b474bee0b02b3be17d63a884ede1f18e2cb5191126fbb1f`. Its Linux/amd64 suite passed 1,397 tests, and its staff JavaScript suite passed 6.

The private pilot passed 12 hosted HTTP assertions across accepted startup/restart cycles. It is Stopped with zero replicas and no ingress. Existing identity reuse required no new identity or role grant. Production remains running, and legacy remains stopped. Do not start either pilot or legacy as an automatic resume action.

Two final contract corrections were made before this checkpoint: the library reports the count of deduplicated gallery candidates, and Pete accepts a genuine empty result without a gallery URL. Pete also no longer advertises an unimplemented retrieval instruction. These corrections are newer than the published pilot artifact. Treat that digest as prior evidence, not as a build of the corrected source.

The corrected library source was committed as `188343357dfec538714759624ca65d82f12f8d2b` and built locally as `image-library:simplified-desktop-candidate-20261213`. Its local image ID is `sha256:c0a5827c40499956292dadd0b574aba85eff69295843bb42a87deaa7b9c92d94`; source inventory hash is `eef336b3cedb2ae5a7df3964facf0a69a25114c94f92c55ee4bb06c43dbcfd64`. It passed **1,399 target-runtime tests**, six staff JavaScript tests, readiness/build-identity checks and clean SIGTERM shutdown, with no network for runtime tests/smoke checks. It is **unpublished** and has no verified registry digest. Later documentation commits do not change these runtime inputs. See [provenance](docs/simplification/release-provenance.json).

Pete's feature commit `b1eb61b791cfa6fbf08a3fd43d9e55b4c712209c` is based on main `ccbd9b3601f46765c45ab8ba6571fc008053e4f6` and excludes an unrelated earlier Zoom commit. Its generated catalog changes only the intended article-tool definition. Focused image tests pass 34/34 and the 167-tool catalog snapshot matches. Existing local direct dependencies match the lockfile, but five transitive versions differ; [branch CI](https://github.com/Proxima-Partners/proxima-pete-mcp/actions/runs/49148357252) passed with npm ci and authoritative source validation, providing exact-lock verification. No production Pete deployment occurred. The backend's neutral route must be accepted before deploying its Pete caller.

## Next useful work

Current binding checkpoint: Mike subsequently approved the exact one-time nonsecret lookup and empty-resource/credential-free identity bootstrap; both are complete. Read the public [accepted binding summary](docs/simplification/staff-pilot-preparation.md) and private `/Users/mike-j4c/Documents/ChatGPT/proxima-image-library/pilot-preparation/BINDING_STATUS.md` first. Empty catalog/library, nine custom columns, two credential-free pilot identities, Mike-only staff assignment and two exact reader read grants are verified. The actual shared backend is distinct from staff sign-in. Preserve consumed approvals, attempt markers and journals; do not replay the tools. No credentials, fixture content, deployment or hosting change occurred. Next resolve the shared consumer/key inventory and secure replacement delivery before any new credential/configuration/retirement request. Site-wide permission enumeration was denied; runtime login/delivery is not accepted.

Binding continuation: Mike selected the ProximaPete site and himself as tester; exact IDs are verified privately. Read `credential-remediation-and-bindings.md` and `binding-bootstrap-proposal.json` in the private packet. Two empty isolated structures and two credential-free identities are proposed inside the chosen mixed-use site. The shared registration has a broader actual grant than its declarations suggested and is not accepted as the isolated reader. A separately reviewed one-time metadata-only settings-binding probe requires an explicit exception to the no-appsettings-read rule. No credential mutation, new resource creation, fixture upload or deployment occurred.

The December 13 Desktop resume completed read-only branch, runtime inventory, Azure and nonsecret identity-metadata verification, independent pilot reviews and a network-isolated synthetic preparation rehearsal. Read [the preparation checkpoint](docs/simplification/staff-pilot-preparation.md). The full private packet is `/Users/mike-j4c/Documents/ChatGPT/proxima-image-library/pilot-preparation/README.md`; it contains fixed/unbound configuration and hashed synthetic fixtures. It is not executable authorization. Both implementation runtime sources are unchanged, the corrected candidate remains unpublished, and the pilot remains Stopped with zero replicas. Credential remediation and exact isolated identity/catalog bindings remain the next gate.

Prepare a concrete isolated staff-sign-in and durable-data pilot so a staff user can search and download approved test images while the Mac is off. Inventory existing approved resources and reuse them where appropriate. Resolve credential readiness before real integrations. Bind SharePoint identities, rights-index publication/write consistency, operating-state durability, writer ownership and rollback before enabling live writes or overlapping workers. Real client certification and signed standalone Mac distribution remain open.

The user approved local implementation, multiple agents, unattended progress, the existing environment, the exact published artifact and one private hosting app. Commit and push of these implementation branches are approved. Additional cloud resources/capacity, identity/permission changes, credentials, real content/data writes, production deployment, DNS, merge/promotion and dedicated-plan retirement retain their separate gates. Do local preparation and produce a concrete reviewable proposal before asking for the next approval. Do not send messages to other people.

## Local evidence and tools

Detailed records are preserved at `/Users/mike-j4c/Documents/Codex/2026-12-12/image-library-azure-review` and `/Users/mike-j4c/Documents/Codex/2026-12-13/image-library-hosted-pilot-review`. The latter contains `hosted-pilot-results.md`, `hosted-pilot-acceptance.json`, the execution journal and the exact private-pilot tools. These are completed execution records, not standing permission to replay cloud operations.

The corrected local build's complete receipt, build log, runtime smoke and private Desktop checkpoint are in `/Users/mike-j4c/Documents/Codex/2026-12-13/image-library-desktop-handoff`. The repository is public; full operational evidence stays in those local review folders. The source and concise handoff are committed on implementation branches, with no merge or deployment implied.

The native review package is `Image Library Manager Review.app` in the December12 review folder. It bundles hashed source, still uses the existing Python environment and is unsigned. It is a prior review package, not a standalone distribution. Do not commit app bundles, secrets, databases, private execution logs or virtual environments.

Use the installed pinned local Azure container lane. Do not add tools, base images, volumes/caches, cloud resources or paid capacity without their required approval. For local visual QA use desktop @Browser; its isolated profile may not be signed in. The previous host was unavailable and Edge was used as a fallback. No browser activity is open at this handoff.

Resume prompt: "Read CODEX_DESKTOP_HANDOFF.md, verify both implementation branches and current Azure state read-only, then prepare the isolated staff-sign-in and durable-data pilot. Preserve existing approvals and do not deploy or write live data without the required scope. Use independent agents for review."
