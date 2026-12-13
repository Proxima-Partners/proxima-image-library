import pytest
from src import app as module
from src.local_client import LocalClient
from src.gallery_workflow import GalleryStore


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv('APP_READ_ONLY', 'false')
    monkeypatch.setattr(module.Config, 'TEST_MODE', True)
    monkeypatch.setattr(module.Config, 'DEV_AUTH_BYPASS', False)
    monkeypatch.setattr(module.Config, 'MAINTENANCE_ADMIN_USERS', ['admin@example.test'])
    monkeypatch.setattr(module.Config, 'MCP_INTERNAL_SECRET', 'fixture-secret')
    store = GalleryStore(tmp_path/'gallery.json')
    monkeypatch.setattr(module, '_gallery_store', lambda: store)
    db = LocalClient(tmp_path/'catalog.json')
    monkeypatch.setattr(module, 'LocalClient', lambda: db)
    monkeypatch.setattr(module, 'get_all_records', db.get_all_records)
    module.app.config.update(TESTING=True)
    result = module.app.test_client()
    with result.session_transaction() as session:
        session['user'] = {'preferred_username': 'admin@example.test'}
        session['_csrf_token'] = 'fixture-csrf'
    return result


def test_preparation_alias_requires_no_automatic_write(client):
    for path in ['/api/mcp/claude-article-auto', '/api/mcp/article/prepare']:
        response = client.post(path, json={'approval_mode': 'auto'},
                               headers={'X-MCP-Secret': 'fixture-secret'})
        assert response.status_code == 409
        assert response.json['code'] == 'selection_approval_required'


def test_exact_picks_survive_unavailable_candidate_and_require_admin(client):
    created = client.post('/api/mcp/preview/session', json={'shortlisted': [
        {'id': 'missing'}, {'id': 'A', 'title': 'A', 'download_url': 'https://images.pexels.com/a'},
        {'id': 'B', 'title': 'B', 'download_url': 'https://images.pexels.com/b'}]},
        headers={'X-MCP-Secret': 'fixture-secret'})
    token = created.json['token']
    base = '/api/mcp/preview/'+token
    state = client.get(base+'/selection').json
    chosen = state['candidates'][1]['candidate_id']
    saved = client.post(base+'/picks', json={'candidate_ids': [chosen], 'version': 1})
    assert saved.json['selection'][0]['id'] == 'A'
    assert saved.json['receipt'] == {}
    assert client.post(base+'/approve', json={}).status_code == 403
    approval = client.post(base+'/approve', headers={'Origin': 'http://localhost'},
                           json={'candidate_ids': [chosen], 'version': 2})
    assert approval.status_code == 200
    payload = {'approval_id': approval.json['approval']['id']}
    result = client.post(base+'/catalog', json=payload, headers={'Origin': 'http://localhost'})
    assert result.status_code == 200
    assert result.json['receipt'][chosen]['status'] == 'held'
    assert 'approval' not in client.get(base+'/selection').json


def test_review_conflicts_and_staff_visibility(client):
    db = module.LocalClient()
    record = db.create_record('example.webp', status='pending-review')
    rid = record['id']
    headers = {'Origin': 'http://localhost'}
    body = {'id': rid, 'status': 'approved', 'expected_status': 'pending-review'}
    assert client.patch('/api/image-status', json=body, headers=headers).status_code == 200
    assert client.patch('/api/image-status', json=body, headers=headers).status_code == 409
    db.create_record('pending.webp', status='pending-review')
    with client.session_transaction() as session:
        session['user'] = {'preferred_username': 'staff@example.test'}
    assert [r['status'] for r in client.get('/api/images').json['images']] == ['approved']
    assert client.patch('/api/image-status', json=body, headers=headers).status_code == 403


def test_legacy_preview_never_invokes_ingest(client, monkeypatch):
    monkeypatch.setattr(module.ingest_poller, 'run_now', lambda **kwargs: pytest.fail('preview wrote'))
    response = client.get('/api/maintenance/folder-ingest?dry_run=true&csrf_token=fixture-csrf')
    assert response.status_code == 409


def test_malformed_gallery_and_review_payloads_fail_cleanly(client):
    for body in ([], 'text', 42):
        response = client.post('/api/mcp/preview/session', json=body,
                               headers={'X-MCP-Secret': 'fixture-secret'})
        assert response.status_code == 400
    assert client.post('/api/mcp/preview/session', json={'shortlisted': [{}]},
                       headers={'X-MCP-Secret': 'fixture-secret'}).status_code == 400
    assert client.patch('/api/image-status', json={'id': 12, 'status': 'approved'},
                        headers={'Origin': 'http://localhost'}).status_code == 400


def test_empty_manual_preparation_is_success_without_gallery(client, monkeypatch):
    from src import stock_client
    monkeypatch.setattr(stock_client, 'search_all_libraries', lambda *args, **kw: {})
    response = client.post('/api/mcp/article/prepare', json={'photo_suggestions': ['picnic']},
                           headers={'X-MCP-Secret': 'fixture-secret'})
    assert response.status_code == 200
    assert response.json['shortlisted_count'] == 0
    assert 'preview_token' not in response.json


def test_reopen_and_retry_require_origin_and_admin(client):
    for action in ('retry', 'reopen'):
        path = '/api/mcp/preview/does-not-exist/'+action
        assert client.post(path, json={}).status_code == 403
        with client.session_transaction() as state:
            state['user'] = {'preferred_username': 'staff@example.test'}
        assert client.post(path, json={}, headers={'Origin': 'http://localhost'}).status_code == 403


@pytest.mark.parametrize('path', ['/api/mcp/article/prepare', '/api/mcp/claude-article-auto'])
def test_article_preparation_counts_unique_candidates_and_preserves_gallery_identity(client, monkeypatch, path):
    from src import stock_client
    photo = {'title': 'A shared garden', 'download_url': 'https://images.pexels.com/synthetic-garden.jpg'}
    # Two different phrases return the same provider asset. GalleryStore
    # deliberately keeps one stable candidate for that source identity.
    monkeypatch.setattr(stock_client, 'search_all_libraries', lambda *args, **kw: [
        {'phrase': phrase, 'pexels': {'results': [dict(photo)]}}
        for phrase in ('neighbors together', 'community garden')
    ])
    response = client.post(path, json={'photo_suggestions': ['neighbors together', 'community garden']},
                           headers={'X-MCP-Secret': 'fixture-secret'})
    assert response.status_code == 200
    payload = response.json
    assert payload['phrase_count'] == 2
    assert payload['shortlisted_count'] == len(payload['shortlisted']) == 1
    candidate = payload['shortlisted'][0]
    assert candidate['candidate_id']
    state = client.get('/api/mcp/preview/' + payload['preview_token'] + '/selection').json
    assert state['candidates'] == payload['shortlisted']
    assert state['receipt'] == {}
    selected = client.post('/api/mcp/preview/' + payload['preview_token'] + '/picks', json={
        'candidate_ids': [candidate['candidate_id']], 'version': state['version']})
    assert selected.status_code == 200
    assert selected.json['selection'][0]['candidate_id'] == candidate['candidate_id']
    assert not module.LocalClient().get_all_records()
