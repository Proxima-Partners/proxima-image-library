import copy

import pytest

from manager.graph_adapter import GraphConfiguration, GraphUnavailable, ReadOnlyGraphAdapter

CONFIG = GraphConfiguration('site.test,site-guid,web-guid', 'catalog-guid', 'drive-guid', 'root-folder')
LIST_PATH = '/v1.0/sites/site.test%2Csite-guid%2Cweb-guid/lists/catalog-guid/items'
FILE_PATH = '/v1.0/drives/drive-guid/items/root-folder/children'
ORIGIN = 'https://graph.microsoft.com'


class Response:
    def __init__(self, data=None, status=200, headers=None, content=b'{}'):
        self.status_code = status
        self.headers = headers or {}
        self.data = data
        self.content = content

    def json(self):
        return copy.deepcopy(self.data)


class Transport:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        response = self.replies.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def record(identity='A'):
    return {'id': identity, 'eTag': '"record-version-4"', 'lastModifiedDateTime': '2026-12-12T12:00:00Z',
            'fields': {'Filename': 'Photo.jpg', 'Alt Text': 'Community photo', 'Status': 'approved',
                       'Location': 'Community/photo.webp', 'HighResLocation': 'photo.jpg', 'Tags': 'Community'}}


def drive_item(identity='photo', name='photo.jpg', folder=False):
    return {'id': identity, 'name': name, 'eTag': '"file-version-2"', 'size': 1234,
            'parentReference': {'driveId': 'drive-guid'},
            **({'folder': {'childCount': 1}} if folder else {'file': {'hashes': {'sha256Hash': 'synthetic-hash'}}})}


def adapter(replies, **kwargs):
    transport = Transport(replies)
    sleeps = []
    obj = ReadOnlyGraphAdapter(CONFIG, enabled=True, transport=transport,
        token_supplier=lambda: 'synthetic-token', sleep=sleeps.append, **kwargs)
    return obj, transport, sleeps


def test_default_disabled_has_no_identity_or_transport_side_effect():
    calls = []
    obj = ReadOnlyGraphAdapter(CONFIG, token_supplier=lambda: calls.append('token'))
    for method in (obj.read_catalog, obj.read_files, obj.scan):
        with pytest.raises(GraphUnavailable, match='disabled'):
            method()
    assert not calls
    assert not any(hasattr(obj, method) for method in ('post', 'patch', 'delete', 'remove', 'repair', 'execute'))


@pytest.mark.parametrize('field,value', [('site_id', ''), ('drive_id', '../drive'), ('folder_id', 'folder/escape'), ('list_id', 'https://other.test')])
def test_explicit_ids_required_without_any_requests(field, value):
    config = {name: getattr(CONFIG, name) for name in ('site_id', 'list_id', 'drive_id', 'folder_id')}
    config[field] = value
    obj = ReadOnlyGraphAdapter(GraphConfiguration(**config), enabled=True)
    with pytest.raises(GraphUnavailable):
        obj.scan()


def test_catalog_pages_preserve_source_ids_fields_and_etags():
    next_page = ORIGIN + LIST_PATH + '?$skiptoken=opaque%2Btoken'
    obj, transport, sleeps = adapter([Response({'value': [record()], '@odata.nextLink': next_page}), Response({'value': [record('B')]})])
    result = obj.read_catalog()
    assert result.complete and result.pages == 2
    assert result.items[0]['etag'] == '"record-version-4"'
    assert result.items[0]['location'] == 'Community/photo.webp'
    assert result.items[0]['fields']['Status'] == 'approved'
    assert [item['id'] for item in result.items] == ['A', 'B']
    assert transport.calls[1][0] == next_page
    assert all(call[1] == {'headers': {'Authorization': 'Bearer synthetic-token', 'Accept': 'application/json'}, 'timeout': 15, 'allow_redirects': False} for call in transport.calls)
    assert sleeps == []
    assert 'synthetic-token' not in str(result.report())


@pytest.mark.parametrize('link', [
    'https://other.test' + LIST_PATH,
    'http://graph.microsoft.com' + LIST_PATH,
    'https://graph.microsoft.com.evil.test' + LIST_PATH,
    'https://graph.microsoft.com:443' + LIST_PATH,
    'https://user:password@graph.microsoft.com' + LIST_PATH,
    ORIGIN + LIST_PATH.replace('catalog-guid', 'another-list'),
    ORIGIN + LIST_PATH + '/../../users',
    ORIGIN + LIST_PATH + '#fragment',
    '/v1.0/users', 'https://[malformed',
])
def test_untrusted_next_page_is_incomplete_and_receives_no_token(link):
    obj, transport, _ = adapter([Response({'value': [record()], '@odata.nextLink': link})])
    result = obj.read_catalog()
    assert not result.complete
    assert result.errors == ['untrusted_pagination']
    assert len(result.items) == 1 and len(transport.calls) == 1
    assert 'password' not in str(result.report())


def test_expired_token_after_first_page_preserves_partial_scan_without_reauthentication():
    obj, transport, _ = adapter([Response({'value': [record()], '@odata.nextLink': ORIGIN + LIST_PATH + '?$skiptoken=next'})])
    count = []

    def token():
        count.append(1)
        if len(count) == 2:
            raise ValueError('expired secret data must never escape')
        return 'synthetic-token'

    obj.token_supplier = token
    result = obj.read_catalog()
    assert not result.complete and result.errors == ['delegated_sign_in_required']
    assert len(transport.calls) == 1 and len(result.items) == 1
    assert 'secret' not in str(result.report())


@pytest.mark.parametrize('status,code', [(401, 'delegated_sign_in_required'), (403, 'resource_access_denied'), (302, 'graph_read_failed')])
def test_auth_failure_and_redirect_never_replay(status, code):
    obj, transport, sleeps = adapter([Response({'error': {'message': 'private-data'}}, status)])
    result = obj.read_catalog()
    assert not result.complete and result.errors == [code]
    assert len(transport.calls) == 1 and sleeps == []


@pytest.mark.parametrize('first', [Response(status=429, headers={'Retry-After': '2'}), Response(status=503), TimeoutError('private endpoint')])
def test_transient_get_retries_once(first):
    obj, transport, sleeps = adapter([first, Response({'value': [record()]})])
    result = obj.read_catalog()
    assert result.complete and len(transport.calls) == 2 and len(sleeps) == 1
    assert transport.calls[0] == transport.calls[1]


def test_repeated_transient_failure_stops_after_one_retry():
    obj, transport, sleeps = adapter([Response(status=503), Response(status=503)])
    result = obj.read_catalog()
    assert not result.complete and len(transport.calls) == 2 and len(sleeps) == 1


def test_long_retry_after_does_not_block_or_retry_early():
    obj, transport, sleeps = adapter([Response(status=429, headers={'Retry-After': '100'})])
    result = obj.read_catalog()
    assert result.errors == ['retry_later'] and len(transport.calls) == 1 and not sleeps


def test_independent_recursive_file_inventory_includes_unlisted_files_and_etags():
    obj, transport, _ = adapter([
        Response({'value': [record()]}),
        Response({'value': [drive_item('sub', 'Community', True), drive_item('unlisted', 'unlisted.png')]}),
        Response({'value': [drive_item()]}),
    ])
    result = obj.scan()
    assert result['complete'] and result['missing_file_diagnosis_available']
    assert result['removal_allowed'] is False
    files = result['files']['items']
    assert {f['relative_path'] for f in files} == {'Community', 'unlisted.png', 'Community/photo.jpg'}
    assert all(f['etag'] == '"file-version-2"' for f in files)
    assert transport.calls[1][0].startswith(ORIGIN + FILE_PATH)
    assert transport.calls[2][0].startswith(ORIGIN + '/v1.0/drives/drive-guid/items/sub/children')


def test_partial_drive_scan_never_claims_orphan_diagnosis():
    obj, _, _ = adapter([
        Response({'value': [record()]}),
        Response({'value': [drive_item()], '@odata.nextLink': ORIGIN + FILE_PATH + '?$skiptoken=next'}),
        Response(status=403),
    ])
    result = obj.scan()
    assert result['catalog']['complete'] and not result['files']['complete']
    assert not result['complete'] and not result['missing_file_diagnosis_available']
    assert not result['removal_allowed']
    assert len(result['files']['items']) == 1


@pytest.mark.parametrize('kwargs,code', [({'max_pages': 1}, 'page_limit_reached'), ({'max_items': 1}, 'item_limit_reached'), ({'max_requests': 1}, 'request_limit_reached')])
def test_bounded_catalog_scan_is_never_a_complete_empty_catalog(kwargs, code):
    obj, _, _ = adapter([Response({'value': [record()], '@odata.nextLink': ORIGIN + LIST_PATH + '?$skiptoken=next'}), Response({'value': [record('B')]})], **kwargs)
    result = obj.read_catalog()
    assert not result.complete and result.errors == [code]
    assert len(result.items) == 1


def test_catalog_and_drive_share_a_total_request_budget():
    obj, transport, _ = adapter([Response({'value': [record()]})], max_requests=1)
    result = obj.scan()
    assert result['files']['errors'] == ['request_limit_reached']
    assert not result['complete'] and len(transport.calls) == 1


def test_duplicate_catalog_ids_and_malformed_page_are_incomplete():
    for data in ({'value': [record(), record()]}, {'value': 'not-a-list'}, {'value': [{}]}):
        obj, _, _ = adapter([Response(data)])
        assert not obj.read_catalog().complete


def test_graph_response_size_limit_and_folder_cycles_are_explicit():
    obj, _, _ = adapter([Response({'value': []}, content=b'x' * (2*1024*1024+1))])
    assert obj.read_catalog().errors == ['response_limit_reached']
    obj, _, _ = adapter([Response({'value': [drive_item('root-folder', 'Root', True)]})])
    assert obj.read_files().errors == ['folder_cycle']


def test_file_pages_retain_exact_remote_paths_without_synthesizing_catalog_entries():
    next_page = ORIGIN + FILE_PATH + '?$skiptoken=opaque'
    obj, transport, _ = adapter([Response({'value': [drive_item()], '@odata.nextLink': next_page}), Response({'value': [drive_item('extra', 'extra.webp')]})])
    result = obj.read_files()
    assert result.complete and result.pages == 2
    assert {item['relative_path'] for item in result.items} == {'photo.jpg', 'extra.webp'}
    assert transport.calls[1][0] == next_page


def test_escaping_file_page_and_cross_drive_shortcuts_are_incomplete():
    obj, transport, _ = adapter([Response({'value': [drive_item()], '@odata.nextLink': ORIGIN + FILE_PATH.replace('drive-guid', 'another-drive')})])
    result = obj.read_files()
    assert not result.complete and result.errors == ['untrusted_pagination']
    assert len(transport.calls) == 1
    item = drive_item()
    item['remoteItem'] = {'id': 'outside'}
    obj, _, _ = adapter([Response({'value': [item]})])
    assert obj.read_files().errors == ['remote_shortcut_not_scanned']
    item = drive_item()
    item['parentReference']['driveId'] = 'another-drive'
    obj, _, _ = adapter([Response({'value': [item]})])
    assert obj.read_files().errors == ['unexpected_drive_identity']


def test_malformed_parent_cannot_escape_as_a_complete_inventory():
    item = drive_item()
    item['parentReference'] = 'unexpected provider content'
    obj, _, _ = adapter([Response({'value': [item]})])
    result = obj.read_files()
    assert not result.complete and result.errors == ['invalid_drive_parent']


def inventories(records=None, files=None, complete=True):
    from manager.graph_adapter import Inventory
    records = records if records is not None else [ReadOnlyGraphAdapter._record(record())]
    return (Inventory('catalog', records, complete), Inventory('files', files or [], complete))


def normalized_file(path, identity='file-A'):
    result = ReadOnlyGraphAdapter._file(drive_item(identity, path.split('/')[-1]))
    result['relative_path'] = path
    return result


def test_area_aware_join_never_substitutes_a_matching_basename_from_another_area():
    obj, _, _ = adapter([])
    catalog, files = inventories(files=[normalized_file('WebP/Community/photo.webp'), normalized_file('WebP/photo.jpg', 'extra')])
    diagnosis = obj.diagnose(catalog, files)
    assert diagnosis['available'] and diagnosis['matched_count'] == 1
    assert diagnosis['matched'][0]['file_id'] == 'file-A'
    assert diagnosis['matched'][0]['record_etag'] == '"record-version-4"'
    assert diagnosis['missing'] == [{'record_id': 'A', 'record_etag': '"record-version-4"',
        'field': 'original_location', 'area': 'High-Res', 'path': 'High-Res/photo.jpg'}]
    assert diagnosis['unlisted'][0]['path'] == 'WebP/photo.jpg'
    assert diagnosis['unlisted_count'] == 1 and not diagnosis['removal_allowed']


def test_complete_fake_graph_scan_joins_two_catalog_areas_and_keeps_hero_unassessed():
    obj, transport, _ = adapter([
        Response({'value': [record()]}),
        Response({'value': [drive_item('webp-dir', 'WebP', True), drive_item('original-dir', 'High-Res', True), drive_item('hero-dir', 'Hero', True)]}),
        Response({'value': [drive_item('hero', 'hero.webp')]}),
        Response({'value': [drive_item('original', 'photo.jpg')]}),
        Response({'value': [drive_item('community-dir', 'Community', True), drive_item('unlisted', 'extra.webp')]}),
        Response({'value': [drive_item('standard', 'photo.webp')]}),
    ])
    result = obj.scan()
    assert result['complete'] and result['missing_file_diagnosis_available']
    assert result['diagnosis']['matched_count'] == 2
    assert result['diagnosis']['missing_count'] == 0
    assert result['diagnosis']['unlisted_count'] == 1
    assert result['diagnosis']['unassessed_count'] == 1
    assert result['diagnosis']['unassessed_files'][0]['path'] == 'Hero/hero.webp'
    assert len(transport.calls) == 6 and all(call[1]['allow_redirects'] is False for call in transport.calls)
    assert result['removal_allowed'] is False


@pytest.mark.parametrize('which', ['catalog', 'files'])
def test_partial_pair_has_no_authoritative_diagnosis_or_counts(which):
    obj, _, _ = adapter([])
    catalog, files = inventories(files=[normalized_file('WebP/unlisted.webp')])
    (catalog if which == 'catalog' else files).complete = False
    diagnosis = obj.diagnose(catalog, files)
    assert not diagnosis['available'] and diagnosis['errors'] == ['incomplete_inventory']
    for name in ('missing', 'unlisted', 'matched', 'unassessed_files', 'records_without_standard',
                 'records_without_original', 'missing_count', 'unlisted_count', 'matched_count', 'unassessed_count'):
        assert diagnosis[name] is None
    assert diagnosis['removal_allowed'] is False


def test_scan_failure_exposes_partial_items_without_false_zero_missing_count():
    obj, _, _ = adapter([Response({'value': [record()]}), Response(status=403)])
    result = obj.scan()
    assert len(result['catalog']['items']) == 1
    assert not result['missing_file_diagnosis_available']
    assert result['diagnosis']['missing_count'] is None
    assert result['diagnosis']['unlisted_count'] is None


@pytest.mark.parametrize('raw', ['../photo.jpg', '/photo.jpg', 'Community//photo.jpg', 'Community\\photo.jpg', 'Community/./photo.jpg'])
def test_invalid_record_pointer_disables_all_diagnoses(raw):
    obj, _, _ = adapter([])
    r = ReadOnlyGraphAdapter._record(record())
    r['location'] = raw
    catalog, files = inventories(records=[r], files=[normalized_file('WebP/Community/photo.webp')])
    result = obj.diagnose(catalog, files)
    assert not result['available'] and result['errors'] == ['invalid_inventory_pointer']
    assert result['missing_count'] is None and result['unlisted'] is None


def test_sidecar_areas_are_not_reported_as_catalog_orphans():
    obj, _, _ = adapter([])
    catalog, files = inventories(records=[], files=[normalized_file('Metadata/asset.json'), normalized_file('PNG/asset.png', 'png'), normalized_file('Hero-PNG/asset.png', 'hero-png'), normalized_file('Thumbnails/asset.webp', 'thumb')])
    result = obj.diagnose(catalog, files)
    assert result['available'] and result['unlisted_count'] == 0 and result['unassessed_count'] == 4


def test_sharepoint_case_matching_preserves_actual_paths_and_rejects_ambiguous_collisions():
    obj, _, _ = adapter([])
    catalog, files = inventories(files=[normalized_file('webp/community/PHOTO.webp')])
    assert obj.diagnose(catalog, files)['matched_count'] == 1
    files.items.append(normalized_file('WebP/Community/photo.webp', 'another-id'))
    result = obj.diagnose(catalog, files)
    assert not result['available'] and result['errors'] == ['ambiguous_file_path']
    assert result['missing_count'] is None


def test_absent_catalog_references_do_not_invent_missing_file_paths():
    obj, _, _ = adapter([])
    r = ReadOnlyGraphAdapter._record(record())
    r['location'] = ''
    r['original_location'] = ''
    result = obj.diagnose(*inventories(records=[r]))
    assert result['available'] and result['missing_count'] == 0
    assert result['records_without_standard'] == result['records_without_original'] == ['A']


def test_join_enforces_item_limit_even_for_prebuilt_inventory_objects():
    obj, _, _ = adapter([], max_items=1)
    result = obj.diagnose(*inventories(files=[normalized_file('WebP/a.webp'), normalized_file('WebP/b.webp', 'B')]))
    assert not result['available'] and result['errors'] == ['item_limit_reached']
    assert result['unlisted_count'] is None


@pytest.mark.parametrize('kind', ['catalog', 'files'])
def test_diagnosis_rejects_duplicate_source_ids_in_prebuilt_inventory(kind):
    obj, _, _ = adapter([])
    catalog, files = inventories(files=[normalized_file('WebP/photo.webp')])
    selected = catalog if kind == 'catalog' else files
    selected.items.append(copy.deepcopy(selected.items[0]))
    result = obj.diagnose(catalog, files)
    assert not result['available'] and result['errors'] == ['ambiguous_inventory_identity']
    assert result['missing_count'] is None
