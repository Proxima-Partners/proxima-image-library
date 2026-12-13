"""Disabled-by-default, delegated read-only Microsoft Graph inventory.

Construction has no network or identity effects. Callers must explicitly supply
an approved delegated token supplier and an HTTP transport. This module never
imports hosted configuration or implements remote mutations.

Graph contracts verified December 12, 2026
https://learn.microsoft.com/en-us/graph/api/listitem-list?view=graph-rest-1.0
https://learn.microsoft.com/en-us/graph/api/driveitem-list-children?view=graph-rest-1.0
https://learn.microsoft.com/en-us/graph/paging
https://learn.microsoft.com/en-us/graph/throttling
"""
from dataclasses import dataclass, field
import copy
import re
import time
import unicodedata
from urllib.parse import quote, urlsplit

from requests.exceptions import RequestException


class GraphUnavailable(ValueError):
    """A safe reason code with no provider response, URL, or token content."""


@dataclass(frozen=True)
class GraphConfiguration:
    site_id: str
    list_id: str
    drive_id: str
    folder_id: str

    def validate(self):
        for value in (self.site_id, self.list_id, self.drive_id, self.folder_id):
            if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9!_,.:-]{1,1024}', value) or '..' in value:
                raise GraphUnavailable('explicit_resource_ids_required')


@dataclass
class Inventory:
    kind: str
    items: list = field(default_factory=list)
    complete: bool = False
    errors: list = field(default_factory=list)
    pages: int = 0

    def report(self):
        return dict(kind=self.kind, items=copy.deepcopy(self.items), complete=self.complete,
                    errors=list(self.errors), pages=self.pages)


class _Budget:
    def __init__(self, maximum):
        self.maximum = maximum
        self.requests = 0

    def take(self):
        if self.requests >= self.maximum:
            raise GraphUnavailable('request_limit_reached')
        self.requests += 1


class ReadOnlyGraphAdapter:
    ORIGIN = 'https://graph.microsoft.com'
    PREFIX = ORIGIN + '/v1.0'

    def __init__(self, config=None, *, enabled=False, transport=None, token_supplier=None,
                 max_pages=100, max_items=20000, max_requests=250, timeout=15,
                 max_retry_seconds=5, sleep=time.sleep):
        self.enabled = enabled is True
        self.config = config
        self.transport = transport
        self.token_supplier = token_supplier
        self.max_pages = max_pages
        self.max_items = max_items
        self.max_requests = max_requests
        self.timeout = timeout
        self.max_retry_seconds = max_retry_seconds
        self.sleep = sleep

    def _configured(self):
        if not self.enabled:
            raise GraphUnavailable('graph_adapter_disabled')
        if not isinstance(self.config, GraphConfiguration):
            raise GraphUnavailable('explicit_resource_ids_required')
        self.config.validate()
        if not callable(self.token_supplier) or not callable(getattr(self.transport, 'get', None)):
            raise GraphUnavailable('delegated_token_and_transport_required')
        if any(type(v) is not int or v < 1 for v in (self.max_pages, self.max_items, self.max_requests)):
            raise GraphUnavailable('invalid_inventory_limits')
        if not isinstance(self.timeout, (int, float)) or not 0 < self.timeout <= 60:
            raise GraphUnavailable('invalid_inventory_limits')
        if not isinstance(self.max_retry_seconds, (int, float)) or not 0 <= self.max_retry_seconds <= 60:
            raise GraphUnavailable('invalid_inventory_limits')

    def _page_url(self, url, path):
        if not isinstance(url, str) or len(url) > 16384:
            raise GraphUnavailable('untrusted_pagination')
        try:
            parsed = urlsplit(url)
        except ValueError:
            raise GraphUnavailable('untrusted_pagination') from None
        if (parsed.scheme != 'https' or parsed.netloc != 'graph.microsoft.com'
                or parsed.path != path or parsed.fragment or parsed.username or parsed.password
                or '\\' in url or any(ord(c) < 32 for c in url)):
            raise GraphUnavailable('untrusted_pagination')
        return url

    def _get(self, url, path, budget):
        # Validate BEFORE consulting the token supplier or transport.
        self._page_url(url, path)
        for attempt in range(2):
            budget.take()
            try:
                token = self.token_supplier()
            except Exception:
                raise GraphUnavailable('delegated_sign_in_required') from None
            if not isinstance(token, str) or not token or any(c.isspace() for c in token):
                raise GraphUnavailable('delegated_sign_in_required')
            try:
                response = self.transport.get(url, headers={'Authorization': 'Bearer ' + token,
                    'Accept': 'application/json'}, timeout=self.timeout, allow_redirects=False)
            except (TimeoutError, ConnectionError, RequestException):
                if attempt == 0:
                    self.sleep(min(1, self.max_retry_seconds))
                    continue
                raise GraphUnavailable('transport_unavailable') from None
            status = response.status_code
            if status == 401:
                # Interactive sign-in is always an explicit caller action.
                raise GraphUnavailable('delegated_sign_in_required')
            if status == 403:
                raise GraphUnavailable('resource_access_denied')
            if status in (429, 502, 503, 504) and attempt == 0:
                retry = response.headers.get('Retry-After', '1')
                try:
                    delay = int(retry)
                except (TypeError, ValueError):
                    raise GraphUnavailable('retry_later') from None
                if not 0 <= delay <= self.max_retry_seconds:
                    raise GraphUnavailable('retry_later')
                self.sleep(delay)
                continue
            if status != 200:
                raise GraphUnavailable('graph_read_failed')
            if len(getattr(response, 'content', b'')) > 2 * 1024 * 1024:
                raise GraphUnavailable('response_limit_reached')
            try:
                data = response.json()
            except (TypeError, ValueError):
                raise GraphUnavailable('invalid_inventory_response') from None
            if not isinstance(data, dict) or not isinstance(data.get('value'), list):
                raise GraphUnavailable('invalid_inventory_response')
            return data
        raise GraphUnavailable('graph_read_failed')

    def _collection(self, path, result, normalize, budget):
        url = self.ORIGIN + path + '?$top=200' + ('&$expand=fields' if result.kind == 'catalog' else '')
        seen = set()
        while url:
            if url in seen:
                raise GraphUnavailable('pagination_cycle')
            if result.pages >= self.max_pages:
                raise GraphUnavailable('page_limit_reached')
            seen.add(url)
            data = self._get(url, path, budget)
            result.pages += 1
            for item in data['value']:
                if len(result.items) >= self.max_items:
                    raise GraphUnavailable('item_limit_reached')
                result.items.append(normalize(item))
            url = data.get('@odata.nextLink')
            if url is not None and (not isinstance(url, str) or not url):
                raise GraphUnavailable('invalid_pagination')

    @staticmethod
    def _record(item):
        if not isinstance(item, dict) or not isinstance(item.get('id'), str) or not item['id'] or not isinstance(item.get('fields'), dict):
            raise GraphUnavailable('invalid_catalog_record')
        fields = copy.deepcopy(item['fields'])
        return dict(id=item['id'], etag=item.get('eTag') or item.get('@odata.etag'),
                    name=fields.get('Filename') or fields.get('Title') or '',
                    location=fields.get('Location', ''), original_location=fields.get('HighResLocation') or fields.get('High-Res Location', ''),
                    alt_text=fields.get('Alt Text') or fields.get('AltText') or '',
                    tags=fields.get('Tags', ''), status=fields.get('Status', ''),
                    source=fields.get('Source', ''), image_hash=fields.get('ImageHash') or fields.get('Image Hash', ''),
                    slug=fields.get('Slug', ''), modified_at=item.get('lastModifiedDateTime'), fields=fields)

    @staticmethod
    def _file(item):
        if not isinstance(item, dict) or not isinstance(item.get('id'), str) or not item['id'] or not isinstance(item.get('name'), str):
            raise GraphUnavailable('invalid_drive_item')
        if item.get('parentReference') is not None and not isinstance(item['parentReference'], dict):
            raise GraphUnavailable('invalid_drive_parent')
        folder = isinstance(item.get('folder'), dict)
        if not folder and not isinstance(item.get('file'), dict):
            raise GraphUnavailable('unsupported_drive_item')
        if item.get('remoteItem'):
            raise GraphUnavailable('remote_shortcut_not_scanned')
        return dict(id=item['id'], name=item['name'], etag=item.get('eTag') or item.get('@odata.etag'),
                    size=item.get('size'), kind='folder' if folder else 'file',
                    parent=copy.deepcopy(item.get('parentReference') or {}),
                    modified_at=item.get('lastModifiedDateTime'),
                    hashes=copy.deepcopy((item.get('file') or {}).get('hashes', {})))

    def read_catalog(self, _budget=None):
        self._configured()
        result = Inventory('catalog')
        try:
            path = '/v1.0/sites/' + quote(self.config.site_id, safe='') + '/lists/' + quote(self.config.list_id, safe='') + '/items'
            self._collection(path, result, self._record, _budget or _Budget(self.max_requests))
            ids = [r['id'] for r in result.items]
            if len(ids) != len(set(ids)):
                raise GraphUnavailable('duplicate_catalog_identity')
            result.complete = True
        except GraphUnavailable as exc:
            result.errors.append(str(exc))
        return result

    def read_files(self, _budget=None):
        self._configured()
        result = Inventory('files')
        budget = _budget or _Budget(self.max_requests)
        pending = [(self.config.folder_id, '')]
        seen = set()
        try:
            while pending:
                folder_id, relative = pending.pop()
                if folder_id in seen:
                    raise GraphUnavailable('folder_cycle')
                seen.add(folder_id)
                if not re.fullmatch(r'[A-Za-z0-9!_,.:-]{1,1024}', folder_id) or '..' in folder_id:
                    raise GraphUnavailable('invalid_folder_identity')
                path = '/v1.0/drives/' + quote(self.config.drive_id, safe='') + '/items/' + quote(folder_id, safe='') + '/children'
                start = len(result.items)
                self._collection(path, result, self._file, budget)
                for item in result.items[start:]:
                    if item['parent'].get('driveId', self.config.drive_id) != self.config.drive_id:
                        raise GraphUnavailable('unexpected_drive_identity')
                    if item['name'] in ('.', '..') or any(c in item['name'] for c in ('/', '\\', '\x00')):
                        raise GraphUnavailable('invalid_drive_path')
                    item['relative_path'] = relative + item['name']
                    if item['kind'] == 'folder':
                        pending.append((item['id'], item['relative_path'] + '/'))
            ids = [r['id'] for r in result.items]
            if len(ids) != len(set(ids)):
                raise GraphUnavailable('duplicate_file_identity')
            result.complete = True
        except GraphUnavailable as exc:
            result.errors.append(str(exc))
        return result

    @staticmethod
    def _path_key(path):
        # Graph returns names, not URL-encoded paths. Do not unquote a filename.
        if (not isinstance(path, str) or not path or len(path) > 4096
                or path.startswith('/') or '\\' in path or any(ord(c) < 32 for c in path)
                or any(part in ('', '.', '..') for part in path.split('/'))):
            raise GraphUnavailable('invalid_inventory_pointer')
        return unicodedata.normalize('NFC', path).casefold()

    def diagnose(self, catalog, files):
        """Compare two completed read inventories, without authorizing a repair.

        Scope is the list's Location under WebP and HighResLocation under
        High-Res. Hero, PNG, Metadata and other sidecar-managed areas are
        explicitly unassessed. Unlisted is a reference discrepancy, not proof
        that a file is unused or safe to remove.
        """
        result = dict(available=False, missing=None, unlisted=None, matched=None,
                      unassessed_files=None, records_without_standard=None,
                      records_without_original=None, missing_count=None,
                      unlisted_count=None, matched_count=None, unassessed_count=None,
                      errors=[], removal_allowed=False,
                      scope=['WebP/Location', 'High-Res/HighResLocation'],
                      notice='Unlisted means absent from the two catalog path fields. Sidecar references and concurrent changes require review before any repair.')
        if not isinstance(catalog, Inventory) or not isinstance(files, Inventory):
            result['errors'] = ['invalid_inventory_pair']
            return result
        if not catalog.complete or not files.complete:
            result['errors'] = ['incomplete_inventory']
            return result
        if len(catalog.items) > self.max_items or len(files.items) > self.max_items:
            result['errors'] = ['item_limit_reached']
            return result
        matched, missing, unlisted, unassessed = [], [], [], []
        without_standard, without_original = [], []
        by_path, referenced = {}, set()
        try:
            for inventory in (catalog, files):
                ids = [item['id'] for item in inventory.items]
                if any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
                    raise GraphUnavailable('ambiguous_inventory_identity')
            for file in files.items:
                if file['kind'] not in ('file', 'folder'):
                    raise GraphUnavailable('invalid_inventory_pair')
                if file['kind'] != 'file':
                    continue
                key = self._path_key(file.get('relative_path'))
                if key in by_path:
                    raise GraphUnavailable('ambiguous_file_path')
                by_path[key] = file
            for record in catalog.items:
                for field_name, area, absent in [('location', 'WebP', without_standard),
                                                  ('original_location', 'High-Res', without_original)]:
                    raw = record.get(field_name)
                    if raw in (None, ''):
                        absent.append(record['id'])
                        continue
                    key = self._path_key(raw)
                    # Catalog fields are relative to their known area, as used
                    # by the hosted delivery routes. Never search by basename.
                    key = self._path_key(area + '/' + raw)
                    referenced.add(key)
                    finding = dict(record_id=record['id'], record_etag=record.get('etag'),
                                   field=field_name, area=area, path=area + '/' + raw)
                    file = by_path.get(key)
                    if file:
                        matched.append(dict(finding, file_id=file['id'], file_etag=file.get('etag')))
                    else:
                        missing.append(finding)
            for key, file in by_path.items():
                if key in referenced:
                    continue
                finding = dict(file_id=file['id'], file_etag=file.get('etag'),
                               path=file['relative_path'], size=file.get('size'))
                if key.split('/', 1)[0] in ('webp', 'high-res'):
                    unlisted.append(finding)
                else:
                    unassessed.append(finding)
        except (KeyError, TypeError, GraphUnavailable) as exc:
            result['errors'] = [str(exc) if isinstance(exc, GraphUnavailable) else 'invalid_inventory_pair']
            return result
        result.update(available=True, missing=missing, unlisted=unlisted, matched=matched,
                      unassessed_files=unassessed, records_without_standard=without_standard,
                      records_without_original=without_original, missing_count=len(missing),
                      unlisted_count=len(unlisted), matched_count=len(matched), unassessed_count=len(unassessed))
        return result

    def scan(self):
        self._configured()
        budget = _Budget(self.max_requests)
        catalog = self.read_catalog(budget)
        files = self.read_files(budget)
        diagnosis = self.diagnose(catalog, files)
        return dict(catalog=catalog.report(), files=files.report(), diagnosis=diagnosis,
                    complete=catalog.complete and files.complete,
                    removal_allowed=False,
                    missing_file_diagnosis_available=diagnosis['available'],
                    notice='Read-only inventory. No removal or repair is authorized by this report.')
