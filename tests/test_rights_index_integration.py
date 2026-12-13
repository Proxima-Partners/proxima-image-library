"""Independent fake-transport checks of rights-index identity and bounded reads."""
import copy
import json
from types import SimpleNamespace

import pytest

from src import app as module
from src.rights_index import build_index, encoded, IndexUnavailable
from src.rights_index_graph import BoundedGraphReader, GraphRightsIndex


class Response:
    def __init__(self, payload=b'{}', status=200, headers=None):
        self.payload = payload
        self.status_code = status
        self.headers = headers or {}
        self.closed = False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise ValueError('Synthetic provider error')

    def iter_content(self, chunk_size):
        for i in range(0, len(self.payload), 3):
            yield self.payload[i:i+3]

    def close(self):
        self.closed = True


class Graph:
    GRAPH_BASE = 'https://graph.microsoft.com/v1.0'
    drive_id = 'accepted-drive'

    def _headers(self):
        return {'Authorization': 'Bearer synthetic-offline-token'}


def document():
    return {'slug': 'a', 'standard': {'location': 'Community/a.webp'},
            'rights': {'approvedChannels': ['web'], 'expiration': 'perpetual',
                       'licenseType': 'internal', 'source': 'Internal', 'modelRelease': 'not-required',
                       'verification': {'status': 'verified', 'verifiedBy': 'synthetic-reviewer',
                                        'verifiedOn': '2026-12-12', 'evidence': 'Synthetic local release fixture'}}}


def source_record():
    return {'id': 'record-A', 'fields': {'Slug': 'a', 'Location': 'Community/a.webp', 'Status': 'approved'}}


@pytest.mark.parametrize('base', ['https://other.example.test/v1.0', 'http://graph.microsoft.com/v1.0',
    'https://user:password@graph.microsoft.com/v1.0', 'https://graph.microsoft.com/v1.0/other',
    'https://graph.microsoft.com/v1.0?alternate=1', 'https://graph.microsoft.com.evil.test/v1.0'])
def test_unaccepted_graph_base_never_receives_a_request_or_bearer(base):
    graph = Graph()
    graph.GRAPH_BASE = base
    calls = []
    with pytest.raises(IndexUnavailable):
        reader = BoundedGraphReader(graph, http_get=lambda *a, **kw: calls.append((a, kw)))
        reader.read_file('Images/Metadata/a.json')
    assert calls == []


@pytest.mark.parametrize('target', [Graph.GRAPH_BASE + '/users',
    Graph.GRAPH_BASE + '/drives/another-drive/root:/Images/Metadata:/children?$skiptoken=x',
    Graph.GRAPH_BASE + '/drives/accepted-drive/root:/Other/Metadata:/children?$skiptoken=x',
    'https://other.example.test/v1.0/users'])
def test_metadata_pagination_cannot_leave_the_exact_collection(target):
    calls = []
    response = Response(encoded({'value': [], '@odata.nextLink': target}))

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return response

    with pytest.raises(IndexUnavailable):
        list(BoundedGraphReader(Graph(), http_get=get).metadata_pages('Images/Metadata'))
    assert len(calls) == 1
    assert response.closed


def test_exact_collection_pagination_preserves_opaque_token():
    calls = []
    next_url = Graph.GRAPH_BASE + '/drives/accepted-drive/root:/Images/Metadata:/children?$skiptoken=opaque%2Btoken'
    replies = [Response(encoded({'value': [{'name': 'a.json'}], '@odata.nextLink': next_url})), Response(encoded({'value': []}))]

    def get(url, **kwargs):
        calls.append(url)
        return replies.pop(0)

    result = list(BoundedGraphReader(Graph(), http_get=get).metadata_pages('Images/Metadata'))
    assert result == [[{'name': 'a.json'}], []]
    assert calls[1] == next_url


def test_content_redirect_strips_all_original_credentials_and_closes_responses():
    calls, replies = [], [Response(status=302, headers={'Location': 'https://tenant.sharepoint.com/content'}), Response(b'file')]

    class CredentialGraph(Graph):
        def _headers(self):
            return {'Authorization': 'Bearer synthetic-offline-token', 'Cookie': 'synthetic-cookie', 'X-Secret': 'synthetic-secret'}

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return replies[len(calls)-1]

    assert BoundedGraphReader(CredentialGraph(), http_get=get).read_file('Images/Metadata/a.json') == b'file'
    assert calls[1][1]['headers'] == {'Cache-Control': 'no-cache'}
    assert all(response.closed for response in replies)


def test_hosted_index_reads_only_index_and_matched_sidecar_with_no_enumeration():
    current = source_record()
    value = build_index([('a.json', document())], 'generation-A', complete=True, catalog_records=[current])
    reads = []

    class Reader:
        def read_file(self, path, limit):
            reads.append(path)
            return encoded(value if path.endswith('_rights-index.json') else document())

        def metadata_pages(self, folder):
            pytest.fail('Delivery must not enumerate the metadata directory')

    config = SimpleNamespace(RIGHTS_INDEX_PATH='Images/Metadata/_rights-index.json', RIGHTS_INDEX_GENERATION='generation-A', SHAREPOINT_IMAGE_FOLDER='Images')
    obj = GraphRightsIndex(config, Graph(), reader=Reader())
    _, names, _ = obj.lookup('Community/a.webp', 'WebP')
    assert names == ['a.json']
    assert obj.read_sidecar('a.json')['slug'] == 'a'
    assert reads == ['Images/Metadata/_rights-index.json', 'Images/Metadata/a.json']


@pytest.mark.parametrize('delta', [{'Slug': 'b', 'Location': 'Other/b.webp'}, {'Location': 'Other/a.webp'}, {'Location': ''}])
def test_delivery_rejects_stale_index_mapping_to_a_changed_current_record(monkeypatch, delta):
    original = source_record()
    current = copy.deepcopy(original)
    current['fields'].update(delta)
    index = build_index([('a.json', document())], 'generation-A', complete=True, catalog_records=[original])
    reads = []

    class Catalog:
        def get_record(self, record_id):
            assert record_id == 'record-A'
            return current

        def get_all_records(self):
            pytest.fail('Hosted delivery requires bounded individual catalog reads')

    class Reader:
        def read_file(self, path, limit):
            reads.append(path)
            return encoded(index if path.endswith('_rights-index.json') else document())

    real = GraphRightsIndex
    monkeypatch.setattr('src.rights_index_graph.GraphRightsIndex', lambda cfg, client: real(cfg, client, reader=Reader()))
    monkeypatch.setattr(module, 'get_client', Catalog)
    monkeypatch.setattr(module, 'get_sp_client', Graph)
    for name, value in {'STORAGE_MODE': 'sharepoint', 'SHAREPOINT_IMAGE_FOLDER': 'Images',
                        'RIGHTS_INDEX_PATH': 'Images/Metadata/_rights-index.json',
                        'RIGHTS_INDEX_GENERATION': 'generation-A', 'ALLOW_LEGACY_UNVERIFIED_DELIVERY': False}.items():
        monkeypatch.setattr(module.Config, name, value)
    with module.app.test_request_context('/image?path=Community/a.webp'):
        response = module._delivery_denial('Community/a.webp', 'WebP')
    assert response is not None and response.status_code == 403
    assert len(reads) <= 2


def test_changed_sidecar_pointer_cannot_reuse_an_old_same_slug_alias():
    original = source_record()
    index = build_index([('a.json', document())], 'generation-A', complete=True, catalog_records=[original])
    changed = document()
    changed['standard']['location'] = 'Other/a.webp'

    class Reader:
        def read_file(self, path, limit):
            return encoded(index if path.endswith('_rights-index.json') else changed)

    config = SimpleNamespace(STORAGE_MODE='sharepoint', RIGHTS_INDEX_PATH='Images/Metadata/_rights-index.json',
                             RIGHTS_INDEX_GENERATION='generation-A', SHAREPOINT_IMAGE_FOLDER='Images',
                             ALLOW_LEGACY_UNVERIFIED_DELIVERY=False)
    from src.asset_access import denial_for_location
    real = GraphRightsIndex
    from unittest.mock import patch
    with patch('src.rights_index_graph.GraphRightsIndex', lambda cfg, graph: real(cfg, graph, reader=Reader())):
        reason = denial_for_location('Community/a.webp', config, Graph, area='WebP', read_catalog_items=lambda ids: [original])
    assert reason is not None


@pytest.mark.parametrize('limits', [{'max_requests': 1}, {'max_bytes': 3}])
def test_shared_request_and_byte_budgets_abort_without_partial_success(limits):
    responses, calls = [], []
    def get(url, **kwargs):
        calls.append(url)
        response = Response(b'long-response', status=302 if limits.get('max_requests') else 200,
                            headers={'Location': 'https://tenant.sharepoint.com/file'} if limits.get('max_requests') else {})
        responses.append(response)
        return response
    reader = BoundedGraphReader(Graph(), http_get=get, **limits)
    with pytest.raises(IndexUnavailable):
        reader.read_file('Images/Metadata/a.json')
    assert all(response.closed for response in responses)
    assert len(calls) == 1


@pytest.mark.parametrize('generation', ['', 'not-the-index-generation'])
def test_missing_or_changed_index_configuration_never_starts_a_scan(generation):
    index = build_index([('a.json', document())], 'generation-A', complete=True, catalog_records=[source_record()])
    reads = []
    class Reader:
        def read_file(self, path, limit):
            reads.append(path)
            return encoded(index)
        def metadata_pages(self, folder):
            pytest.fail('A stale index must not trigger delivery-time enumeration')
    config = SimpleNamespace(RIGHTS_INDEX_PATH='Images/Metadata/_rights-index.json',
        RIGHTS_INDEX_GENERATION=generation, SHAREPOINT_IMAGE_FOLDER='Images')
    with pytest.raises(IndexUnavailable):
        GraphRightsIndex(config, Graph(), reader=Reader()).lookup('Community/a.webp', 'WebP')
    assert len(reads) <= 1


def test_declared_partial_index_never_starts_a_sidecar_read_or_scan():
    index = build_index([('a.json', document())], 'generation-A', complete=True, catalog_records=[source_record()])
    index['complete'] = False
    reads = []
    class Reader:
        def read_file(self, path, limit):
            reads.append(path)
            assert path.endswith('_rights-index.json')
            return encoded(index)
        def metadata_pages(self, folder):
            pytest.fail('Partial index must not trigger enumeration')
    config = SimpleNamespace(RIGHTS_INDEX_PATH='Images/Metadata/_rights-index.json',
        RIGHTS_INDEX_GENERATION='generation-A', SHAREPOINT_IMAGE_FOLDER='Images')
    with pytest.raises(IndexUnavailable):
        GraphRightsIndex(config, Graph(), reader=Reader()).lookup('Community/a.webp', 'WebP')
    assert reads == ['Images/Metadata/_rights-index.json']
