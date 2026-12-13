"""Independent offline integration review, including explicit unmet requirements.

These checks use disposable catalogs, injected rights indexes and Flask clients.
They never exercise real MCP clients, Microsoft identity or Graph.
"""
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from src import app as module
from src.catalog_contract import record_version
from src.gallery_workflow import GalleryStore
from src.local_client import LocalClient


@pytest.fixture
def audit(monkeypatch, tmp_path):
    monkeypatch.setenv('APP_READ_ONLY', 'false')
    for name, value in {'TEST_MODE': True, 'DEV_AUTH_BYPASS': False, 'STORAGE_MODE': 'local',
                        'IMAGE_FOLDER': str(tmp_path/'images'), 'MAINTENANCE_ADMIN_USERS': ['a@example.test', 'b@example.test'],
                        'MCP_INTERNAL_SECRET': 'offline-review-secret', 'ALLOW_LEGACY_UNVERIFIED_DELIVERY': False}.items():
        monkeypatch.setattr(module.Config, name, value)
    db = LocalClient(tmp_path/'catalog.json')
    monkeypatch.setattr(module, 'LocalClient', lambda: db)
    monkeypatch.setattr(module, 'get_client', lambda: db)
    monkeypatch.setattr(module, 'get_all_records', db.get_all_records)
    now = [1000]
    gallery = GalleryStore(tmp_path/'galleries.json', clock=lambda: now[0])
    monkeypatch.setattr(module, '_gallery_store', lambda: gallery)
    monkeypatch.setattr(module, 'get_sp_client', lambda: pytest.fail('No Graph client allowed in audit'))
    monkeypatch.setattr(module.requests, 'get', lambda *a, **k: pytest.fail('No external GET allowed in audit'))
    monkeypatch.setattr(module.requests, 'post', lambda *a, **k: pytest.fail('No external POST allowed in audit'))
    monkeypatch.setattr(module.requests, 'patch', lambda *a, **k: pytest.fail('No external PATCH allowed in audit'))
    module.app.config.update(TESTING=True)
    client = module.app.test_client()
    context = SimpleNamespace(client=client, db=db, gallery=gallery, root=tmp_path/'images', now=now)

    def login(email='a@example.test'):
        with client.session_transaction() as session:
            session.clear()
            if email:
                session['user'] = {'preferred_username': email}
            session['_csrf_token'] = 'offline-review-csrf'

    def asset(status='approved', rights=True):
        path = context.root/'WebP/Community/photo.webp'
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new('RGB', (24, 16), '#657585').save(path, format='WEBP')
        row = db.create_record('photo.webp', status=status, location='Community/photo.webp', slug='photo')
        if rights:
            document = {'slug': 'photo', 'standard': {'location': 'Community/photo.webp'},
                        'rights': {'approvedChannels': ['web'], 'expiration': 'perpetual', 'licenseType': 'internal', 'source': 'Internal', 'modelRelease': 'not-required',
                       'verification': {'status': 'verified', 'verifiedBy': 'synthetic-reviewer',
                                        'verifiedOn': '2026-12-12', 'evidence': 'Synthetic local release fixture'}}}
            folder = context.root/'Metadata'
            folder.mkdir(exist_ok=True)
            (folder/'photo.json').write_text(json.dumps(document))
        return row

    def create(candidates=None):
        if candidates is None:
            candidates = [{'id': 'stock-A', 'library': 'pexels', 'download_url': 'https://images.pexels.com/synthetic.jpg'}]
        response = client.post('/api/mcp/preview/session', json={'shortlisted': candidates}, headers={'X-MCP-Secret': 'offline-review-secret'})
        assert response.status_code == 200
        token = response.json['token']
        return token, '/api/mcp/preview/' + token

    context.login, context.asset, context.create = login, asset, create
    login()
    return context


ORIGIN = {'Origin': 'http://localhost'}


def save_picks(audit, base):
    state = audit.client.get(base+'/selection').json
    ids = [i['candidate_id'] for i in state['candidates']]
    response = audit.client.post(base+'/picks', json={'candidate_ids': ids, 'version': state['version']})
    assert response.status_code == 200
    return ids, response.json['version']


@pytest.mark.parametrize('status', ['pending-review', 'rejected', 'archived'])
def test_plan_requires_fresh_catalog_approval_for_delivery(audit, status):
    audit.asset(status=status)
    audit.login('staff@example.test')
    response = audit.client.get('/image?path=Community/photo.webp')
    assert response.status_code == 403


def test_plan_requires_rights_hold_without_sidecar(audit):
    audit.asset(rights=False)
    audit.login('staff@example.test')
    assert audit.client.get('/image?path=Community/photo.webp').status_code == 403


def test_recorded_rights_revocation_blocks_the_same_url_and_prevents_cache_reuse(audit):
    audit.asset()
    audit.login('staff@example.test')
    url = '/image?path=Community/photo.webp'
    first = audit.client.get(url)
    assert first.status_code == 200
    assert first.headers['Cache-Control'] == 'private, no-store'
    path = audit.root/'Metadata/photo.json'
    value = json.loads(path.read_text())
    value['rights']['verification']['status'] = 'revoked'
    path.write_text(json.dumps(value))
    revoked = audit.client.get(url, headers={'If-None-Match': first.headers.get('ETag', '"old"')})
    assert revoked.status_code == 403
    assert revoked.headers['Cache-Control'] == 'private, no-store'


def test_public_picks_never_approve_or_expose_approval(audit):
    _, base = audit.create()
    audit.login(None)
    ids, version = save_picks(audit, base)
    assert audit.client.get(base+'/selection').json['receipt'] == {}
    for action in ('approve', 'catalog', 'retry', 'reopen'):
        response = audit.client.post(base+'/'+action, json={'actor': 'a@example.test', 'candidate_ids': ids, 'version': version}, headers=ORIGIN)
        assert response.status_code == 401
    assert not audit.db.get_all_records()


def test_staff_cannot_spoof_admin_using_actor_field(audit):
    _, base = audit.create()
    ids, version = save_picks(audit, base)
    audit.login('staff@example.test')
    for action in ('approve', 'catalog', 'retry', 'reopen'):
        response = audit.client.post(base+'/'+action, json={'actor': 'a@example.test', 'candidate_ids': ids, 'version': version}, headers=ORIGIN)
        assert response.status_code == 403


def test_approval_is_bound_to_the_authenticated_operator(audit):
    _, base = audit.create()
    ids, version = save_picks(audit, base)
    response = audit.client.post(base+'/approve', json={'candidate_ids': ids, 'version': version, 'actor': 'b@example.test'}, headers=ORIGIN)
    assert response.status_code == 200
    approval = response.json['approval']
    assert approval['actor'] == 'a@example.test'
    assert 'approval' not in audit.client.get(base+'/selection').json
    audit.login('b@example.test')
    denied = audit.client.post(base+'/catalog', json={'approval_id': approval['id'], 'actor': 'a@example.test'}, headers=ORIGIN)
    assert denied.status_code == 403
    assert audit.client.get(base+'/selection').json['receipt'] == {}


def test_gallery_rejects_changed_catalog_before_approval(audit):
    row = audit.asset()
    _, base = audit.create([{'id': row['id'], 'type': 'internal', 'library': 'internal', 'location': 'Community/photo.webp'}])
    ids, version = save_picks(audit, base)
    audit.db.patch_fields(row['id'], {'Alt Text': 'Changed by another reviewer'})
    response = audit.client.post(base+'/approve', json={'candidate_ids': ids, 'version': version}, headers=ORIGIN)
    assert response.status_code == 409


def test_plan_requires_gallery_approval_to_recheck_changed_source_rights(audit):
    row = audit.asset()
    _, base = audit.create([{'id': row['id'], 'type': 'internal', 'library': 'internal', 'location': 'Community/photo.webp'}])
    ids, version = save_picks(audit, base)
    path = audit.root/'Metadata/photo.json'
    document = json.loads(path.read_text())
    document['rights']['verification']['status'] = 'revoked'
    path.write_text(json.dumps(document))
    response = audit.client.post(base+'/approve', json={'candidate_ids': ids, 'version': version}, headers=ORIGIN)
    assert response.status_code == 409


def test_plan_requires_internal_gallery_previews_to_use_current_rights_check(audit):
    row = audit.asset()
    direct = 'https://tenant.sharepoint.com/synthetic-direct-image'
    _, base = audit.create([{'id': row['id'], 'type': 'internal', 'library': 'internal', 'location': 'Community/photo.webp', 'download_url': direct}])
    html = audit.client.get(base).text
    assert direct not in html
    assert '/image?path=' in html
    assert direct not in json.dumps(audit.client.get(base+'/selection').json)


def test_review_compare_and_swap_rejects_same_status_metadata_change(audit):
    row = audit.asset(status='pending-review')
    version = record_version(row['fields'])
    audit.db.patch_fields(row['id'], {'Alt Text': 'Updated elsewhere'})
    response = audit.client.patch('/api/image-status', json={'id': row['id'], 'status': 'approved',
        'expected_status': 'pending-review', 'expected_version': version, 'alt_text': 'Old edit'}, headers=ORIGIN)
    assert response.status_code == 409
    assert audit.db.get_all_records()[0]['fields']['Alt Text'] == 'Updated elsewhere'


@pytest.mark.parametrize('action', ['picks', 'approve', 'catalog', 'retry', 'reopen'])
@pytest.mark.parametrize('payload', [[], 'wrong', 42, None])
def test_malformed_gallery_requests_return_clean_400(audit, action, payload):
    _, base = audit.create()
    response = audit.client.post(base+'/'+action, data=json.dumps(payload), content_type='application/json', headers=ORIGIN)
    assert response.status_code == 400
    assert not audit.db.get_all_records()


def test_unknown_outcomes_cannot_be_retried_and_expired_gallery_is_not_public(audit):
    token, base = audit.create()
    ids, version = save_picks(audit, base)
    approval = audit.gallery.approve(token, ids, version, 'a@example.test')
    def uncertain_writer(item, operation_id):
        raise TimeoutError('Synthetic lost response')
    audit.gallery.execute(token, approval['id'], 'a@example.test', uncertain_writer)
    assert audit.gallery.get(token)['receipt'][ids[0]]['status'] == 'unknown'
    response = audit.client.post(base+'/retry', json={'candidate_ids': ids}, headers=ORIGIN)
    assert response.status_code == 409
    audit.now[0] += 3601
    assert audit.client.get(base+'/selection').status_code == 404
    audit.login(None)
    assert audit.client.post(base+'/reopen', json={}, headers=ORIGIN).status_code == 401


@pytest.mark.parametrize('status', ['approved', 'archived'])
def test_indexed_sharepoint_delivery_rechecks_catalog_identity(audit, monkeypatch, status):
    from src.rights_index import build_index
    row = audit.asset(status=status)
    metadata = json.loads((audit.root/'Metadata/photo.json').read_text())
    accepted = build_index([('photo.json', metadata)], 'synthetic-generation',
                           complete=True, catalog_records=[row])

    class AcceptedFakeIndex:
        def __init__(self, config, client):
            pass

        def lookup(self, location, area):
            assert location == 'Community/photo.webp' and area == 'WebP'
            return accepted, ['photo.json'], False

        def read_sidecar(self, name):
            assert name == 'photo.json'
            return metadata

    monkeypatch.setattr(module.Config, 'STORAGE_MODE', 'sharepoint')
    monkeypatch.setattr(module, 'get_sp_client', lambda: object())
    monkeypatch.setattr('src.rights_index_graph.GraphRightsIndex', AcceptedFakeIndex)
    with module.app.test_request_context('/image?path=Community/photo.webp'):
        response = module._delivery_denial('Community/photo.webp', 'WebP')
    if status == 'approved':
        assert response is None
    else:
        assert response is not None and response.status_code == 403


def test_gallery_rechecks_catalog_between_approval_and_execution(audit):
    row = audit.asset()
    _, base = audit.create([{'id': row['id'], 'library': 'internal', 'location': 'Community/photo.webp'}])
    ids, version = save_picks(audit, base)
    approval = audit.client.post(base+'/approve', json={'candidate_ids': ids, 'version': version}, headers=ORIGIN)
    assert approval.status_code == 200
    audit.db.patch_fields(row['id'], {'Status': 'archived'})
    response = audit.client.post(base+'/catalog', json={'approval_id': approval.json['approval']['id']}, headers=ORIGIN)
    assert response.status_code == 409
    assert audit.client.get(base+'/selection').json['receipt'] == {}


def test_internal_gallery_rejects_missing_canonical_catalog_record(audit):
    response = audit.client.post('/api/mcp/preview/session', json={'shortlisted': [
        {'id': 'invented', 'type': 'internal', 'location': 'Community/missing.webp'}]}, headers={'X-MCP-Secret': 'offline-review-secret'})
    assert response.status_code == 400


def test_picks_cannot_replace_canonical_candidate_payload(audit):
    _, base = audit.create()
    state = audit.client.get(base+'/selection').json
    candidate = state['candidates'][0]
    changed = {**candidate, 'download_url': 'https://other.example.test/replacement'}
    response = audit.client.post(base+'/select', json={'selected': [changed], 'version': 1})
    assert response.status_code == 200
    assert response.json['selection'][0]['download_url'] == 'https://images.pexels.com/synthetic.jpg'
    assert response.json['receipt'] == {}


def test_state_changing_gallery_origin_includes_scheme(audit):
    _, base = audit.create()
    ids, version = save_picks(audit, base)
    response = audit.client.post(base+'/approve', base_url='https://localhost',
        json={'candidate_ids': ids, 'version': version}, headers={'Origin': 'http://localhost'})
    assert response.status_code == 403


def test_supplied_review_version_is_not_ignored_without_expected_status(audit):
    row = audit.asset(status='pending-review')
    version = record_version(row['fields'])
    audit.db.patch_fields(row['id'], {'Alt Text': 'A newer description'})
    response = audit.client.patch('/api/image-status', json={
        'id': row['id'], 'status': 'approved', 'expected_version': version}, headers=ORIGIN)
    assert response.status_code in (400, 409)
    assert audit.db.get_all_records()[0]['fields']['Status'] == 'pending-review'


def test_reopening_saved_picks_invalidates_old_approval(audit):
    token, base = audit.create()
    ids, version = save_picks(audit, base)
    approval = audit.client.post(base+'/approve', json={'candidate_ids': ids, 'version': version}, headers=ORIGIN).json['approval']
    audit.now[0] += 3601
    response = audit.client.post(base+'/reopen', json={}, headers=ORIGIN)
    assert response.status_code == 200 and response.json['selected_ids'] == ids
    assert response.json['version'] > version and 'approval' not in response.json
    denied = audit.client.post(base+'/catalog', json={'approval_id': approval['id']}, headers=ORIGIN)
    assert denied.status_code == 403
    assert audit.gallery.get(token)['receipt'] == {}


def test_stale_picks_version_cannot_replace_the_saved_selection(audit):
    _, base = audit.create()
    ids, _ = save_picks(audit, base)
    response = audit.client.post(base+'/picks', json={'candidate_ids': ids, 'version': 1})
    assert response.status_code == 409
    assert audit.client.get(base+'/selection').json['selected_ids'] == ids
