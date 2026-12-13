# Independent local integration review

December 12, 2026. This review covers the current simplification worktree and the approved delivery, review and gallery authorization requirements. It uses isolated records, synthetic images, injected rights indexes and Flask test clients. It supplies no evidence of real ChatGPT, Claude, Microsoft sign-in, SharePoint or hosted acceptance.

The independent audit found several differences that the shared Manager demonstration originally concealed. The lead corrected them during this review, and the regression tests now require the corrected behavior.

| Requirement | Finding and current evidence |
|---|---|
| Current catalog approval controls delivery | The original gate relied on an optional ManagerCatalog method. LocalClient and the real SharePoint client lacked that method. The local gate now reads current record state, and indexed SharePoint delivery checks the matched catalog IDs through fresh individual reads. Both approved and archived accepted-index fixtures are tested to avoid passing merely because an index is unavailable. |
| Incomplete rights remain on hold | Missing rights previously preserved old permissive behavior. The local candidate now holds unknown rights by default. Any future migration use of explicit legacy compatibility requires separate configuration acceptance. |
| Revocation applies to an existing application URL | A recorded verified image is served with private, no-store. Revoking its metadata blocks the same URL even with the prior ETag. This does not revoke a direct provider URL already issued before the candidate. |
| Internal gallery previews use current checks | The old template could render a direct internal download URL supplied with the candidate. Browser output and public selection responses now replace it with the protected gallery-image route. |
| Approval checks current source rights and catalog version | A changed description, catalog status or sidecar right invalidates the saved internal selection before approval or execution. Missing canonical internal records are rejected. |
| Operator identity comes from authentication | A staff account cannot become an administrator by supplying an actor field. One administrator cannot execute another administrator's approval by copying that field. Public selection output omits approval credentials. |
| Gallery updates preserve exact selections | Replacing a candidate's URL in a legacy selection request cannot substitute the canonical candidate. Stale selection versions fail. Unknown outcomes cannot be retried. Reopening saved picks invalidates an older approval. |
| Supplied review versions are honored | A same-status metadata change is detected by the version condition. Supplying a version without the required previous status now returns a clean error instead of silently ignoring the version. |
| State-changing requests use the full origin | The previous helper compared only the host. It now also compares the scheme for gallery authorization and other protected requests. |
| Malformed inputs have bounded outcomes | Invalid JSON value types across picks, approval, catalog, retry and reopen return a clean 400 and create no catalog entry. |

Run the new authorization tests in the existing Linux/amd64 test image with network disabled. The coordinator's acceptance receipt records the exact final source/image identity and combined test total. The individual audit command targets `tests/test_simplification_authorization.py`. It has no expected-failure markers and makes no external calls.

## Remaining acceptance boundaries

The SharePoint indexed-rights fixture validates the application's callback contract and current list state. It does not validate a deployed reverse index, production source-generation publication, actual tenant schema, Graph permissions or latency. Real delegated Graph inventory remains disabled. A consistent writer must update and verify the hosted index before live catalog changes become available.

The gallery's HTTP stock writer intentionally returns a held outcome. No successful stock acquisition or production catalog write has been established. That path still needs the accepted acquisition adapter, current rights decisions, external durable state, verified operator identity and recovery evidence before activation.

The Mac Manager's shared catalog is a local synthetic authority. Its passing concurrency and restore tests do not establish equivalent SharePoint transactions, actual two-person approvals, filesystem lease behavior on the chosen host, or production recovery. The packaged Mac demonstration and real Microsoft sign-in also have separate acceptance requirements.

Actual client tests must identify the client versions, roles, scopes, catalog and build being tested. Two fixture clients with equal local results cannot certify ChatGPT, Claude or another MCP host. Hosted scale-to-zero behavior, storage persistence, cold latency and the operating-cost target remain unmeasured.

No cloud resources, credentials, production data, dependency versions, commits or deployments were changed by this audit. Application source fixes belong to the integration lead. This audit owns only its two new regression files and this report.

## Rights-index peer review

A second independent suite, `tests/test_rights_index_integration.py`, checks the reverse index and its application hookup with fake HTTP responses. It requires a fixed Microsoft Graph base before credentials are consulted, pagination on the exact accepted drive collection, credential stripping across content redirects, closed streamed responses, and enforced shared request and byte budgets. Missing configuration, a changed generation or a partial index cannot initiate a delivery-time metadata scan.

The identity checks require the current catalog ID, canonical slug and standard/original pointers to correspond to the indexed sidecar. Merely finding an approved but unrelated current record is insufficient. A moved or cleared catalog pointer, a changed slug or a newly moved sidecar pointer cannot reuse an old alias. The lead and rights-index owner corrected these cases during review. Accepted hosted lookup tests read only the index and matched sidecar, with no directory enumeration.

These tests exercise the proposed callback and transport contracts using local fixtures. The final combined test receipt must identify the exact integrated source. They do not establish production index publication, actual permissions, tenant contents, client certification or hosted performance.

The final independent run passed all 64 cases across the authorization suite (42) and rights-index integration suite (22), with no skips or expected failures. It ran in the existing Linux/amd64 test container with networking disabled. Verified-rights fixtures include a synthetic reviewer, a valid date and explicit evidence. No status-only verification fixture is treated as accepted permission. `git diff --check` passed.
