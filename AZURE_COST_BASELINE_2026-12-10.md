# Approved Azure cost baseline — December 10, 2026

Mike approved the Azure cutback plan, retaining tool availability with slower
performance and brief maintenance acceptable.

Live portal changes verified on December 10 Pacific:

- Existing `PP-Resources/asp-image-library-p2v3`: P2v3 → **P1v3**, capacity one.
  The resource name and application attachments remain the same.
- Existing `PP-Resources/proximaimagelibrary`: Premium → **Basic**.
  Preflight: 3.08 GiB storage, no private endpoint connections or geo-replications,
  no customer-managed encryption key, and disabled trust/retention/quarantine
  policies. Admin user stays disabled and ABAC repository permissions stay set.

The pricing picker estimates P1v3 compute at $113.15 versus $226.30 for P2v3
per 730-hour month: $113.15/month lower compute run rate. The Basic registry
rate and achieved billing savings need the subsequent Cost Management read.
Do not claim the full subscription budget target as achieved.

Production readiness after the resize reported `ready`, v2.0.0, commit
`2ffc0ff18ad191d1ccc1c185b4ce848b9442de4b`, build `40019125172-1`.
The signed-in homepage loaded the catalog/category counts and all 20 recent
asset thumbnails. This is read-path acceptance, not upload/ingestion testing,
full staging acceptance or a representative load benchmark.

`infra/image-library-pilot.bicep` now retains these cheaper SKUs. Do not deploy
the whole historical pilot template onto production: it includes pilot ingress
and configuration settings unrelated to the cost change. Use narrow SKU-only
updates for future cost corrections. Rehearsal provisioning accepts P1v3 and
the rollback P2v3 tier only, with exact plan ID and capacity one still required.

Rollback, if readiness/performance requires it: restore only P2v3/capacity one
and/or the registry Premium SKU. Preserve images, identities, ABAC, public/SCM
access rules, state, digest and provider configuration. Never delete/recreate
the app or registry as a rollback technique.

All remaining cutback candidates require their planned dependency/capacity
checks. This record does not authorize dropping active workloads, weakening
consent controls, or treating a stopped app as an eliminated compute charge.
