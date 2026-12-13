# Read-only Graph inventory acceptance

December 12, 2026. Local implementation and fake-data acceptance. The adapter is disabled by default and is not wired into a live Manager mode.

`manager/graph_adapter.py` accepts explicit site, catalog list, drive and library-root folder IDs, a delegated token supplier, and an injected HTTP transport. Construction performs no network or sign-in action. The folder ID must identify the library root containing the `WebP` and `High-Res` areas. Pointing it at a category or intake folder changes the inventory scope and requires configuration review before using the results.

The adapter exposes catalog enumeration, file enumeration and diagnosis. It has no create, patch, delete, repair or download operation. The token supplier can be the separately accepted `DelegatedIdentity.graph_token` method. No client secret or hosted configuration is loaded.

## Fake integration sample

Run the installed project environment from the checkout.

```sh
/Users/mike-j4c/Projects/proxima-image-library/.venv/bin/python -m pytest tests/test_manager_graph_adapter.py tests/test_manager_identity.py -q
```

`test_complete_fake_graph_scan_joins_two_catalog_areas_and_keeps_hero_unassessed` injects six fake Graph responses and a synthetic token supplier. Its catalog references `Community/photo.webp` and `photo.jpg`. Its independently enumerated drive contains the following sample paths.

| Drive path relative to the library root | Diagnosis |
|---|---|
| WebP/Community/photo.webp | Matches the catalog Location field |
| High-Res/photo.jpg | Matches HighResLocation |
| WebP/extra.webp | Unlisted in those catalog path fields |
| Hero/hero.webp | Unassessed because the sidecar supplies rendition references |

The completed sample returns two matched references, zero missing references, one unlisted file and one unassessed file. Matching reports retain both the catalog and drive IDs and ETags. No call reaches Microsoft, and every fake transport call is a GET with redirects disabled.

The same tests simulate a denied second page, token expiry, incomplete inventory, a foreign pagination host, a changed list or drive path, an excessive retry delay, conflicting file paths, response limits and duplicate source IDs. Partial results retain observed items, set diagnosis availability to false, and leave missing, unlisted and matched counts as `None`. This means unavailable rather than zero.

## Path and scope rules

`Location` is relative to `WebP/`. `HighResLocation` is relative to `High-Res/`. A same-name file in another directory or area cannot satisfy either reference. Matching compares complete paths using case-insensitive, Unicode-normalized keys while retaining the original path in reports. It rejects absolute paths, traversal, empty segments and backslashes. Graph supplies file names rather than encoded URLs, so the adapter does not URL-decode those names.

Hero, PNG, Hero-PNG, Metadata, thumbnails and other areas remain visible in the file inventory but are unassessed by this catalog-only comparison. A sidecar may reference a file absent from the two list fields. Unlisted never means unused or safe to remove. Blank list fields are reported separately from an explicit path whose file is missing.

Enumerations are bounded by page, item and request limits. Catalog and drive reads share a request budget. Diagnosis rejects oversized prebuilt inventories, and its output is bounded by two references per catalog record plus the enumerated files. One transient GET retry is allowed. Throttling respects a short Retry-After value, and longer delays return a retry-later result. Expired delegated identity requires an explicit sign-in action.

## Remaining acceptance

No live identity, Graph schema, permissions, root-folder scope or remote file consistency has been accepted. The two read inventories do not constitute a transactional snapshot. Files can move between reads. Every report keeps `removal_allowed` false, including a completed scan.

Before a real read-only pilot, verify the configured resource IDs and folder scope, accepted delegated permissions, actual list column mapping, rights and sidecar references, transport response limits, and identity expiry behavior. The UI must show incomplete results and their safe reason codes. Remote mutation, operator authorization, writer ownership, recovery and permanent removal remain separate implementation and acceptance work.

The Graph contracts used here were checked against Microsoft's documentation.

- [List items and expanded fields](https://learn.microsoft.com/en-us/graph/api/listitem-list?view=graph-rest-1.0)
- [List folder children](https://learn.microsoft.com/en-us/graph/api/driveitem-list-children?view=graph-rest-1.0)
- [Follow the returned pagination link](https://learn.microsoft.com/en-us/graph/paging)
- [Throttling and Retry-After](https://learn.microsoft.com/en-us/graph/throttling)
