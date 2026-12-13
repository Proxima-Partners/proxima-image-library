import base64
import hashlib
import io
import json
import sqlite3
import time
from pathlib import Path
import pytest
from PIL import Image
from manager.service import Manager, Conflict
from manager.app import create_app


def image(name='new.png', color='red'):
    stream = io.BytesIO()
    Image.new('RGB', (21, 14), color).save(stream, format='PNG')
    return {'name': name, 'content': base64.b64encode(stream.getvalue()).decode()}


@pytest.fixture
def manager(tmp_path):
    m = Manager(tmp_path)
    m.seed()
    return m


def preview(manager, files=None):
    s = manager.scan(files or [image()])
    return manager.preview(s, [i['key'] for i in s['items'] if not i['duplicate']])


def test_scan_changes_nothing_and_compares_exact_duplicate(manager):
    fixture = manager.seed()[0]
    before = {p.name: p.read_bytes() for p in manager.root.iterdir()}
    scan = manager.scan([fixture, image()])
    assert scan['changes'] == 0
    assert scan['items'][0]['duplicate']
    assert scan['items'][0]['existing_id']
    assert not scan['items'][1]['duplicate']
    assert before == {p.name: p.read_bytes() for p in manager.root.iterdir()}


def test_same_name_different_content_retained(manager):
    p = preview(manager, [image('Picnic.png', 'red'), image('Picnic.png', 'blue')])
    job = manager.execute(p['plan'], p['approval'], True)
    assert len(job['results']) == 2
    assert len({r['id'] for r in job['results']}) == 2


def test_exact_approval_no_changed_selection(manager):
    p = preview(manager)
    p['plan']['items'][0]['name'] = 'swapped.png'
    with pytest.raises(ValueError, match='selection changed'):
        manager.execute(p['plan'], p['approval'], True)
    assert len(manager.assets()) == 2


def test_explicit_confirmation_required(manager):
    p = preview(manager)
    with pytest.raises(ValueError, match='Confirm'):
        manager.execute(p['plan'], p['approval'])
    assert manager.jobs() == []


def test_stale_scan_and_approval_rejected(manager):
    scan = manager.scan([image()])
    p = manager.preview(scan, ['0'])
    a = manager.assets()[0]
    manager.review(a['id'], a['version'], 'archived')
    with pytest.raises(Conflict):
        manager.preview(scan, ['0'])
    with pytest.raises(Conflict):
        manager.execute(p['plan'], p['approval'], True)


def test_expired_approval(manager, monkeypatch):
    p = preview(manager)
    monkeypatch.setattr(time, 'time', lambda: p['plan']['expires'] + 1)
    with pytest.raises(Conflict, match='expired'):
        manager.execute(p['plan'], p['approval'], True)


def test_paused_import_survives_restart_and_resume_is_once(manager):
    p = preview(manager, [image('A.png', 'red'), image('B.png', 'blue')])
    job = manager.execute(p['plan'], p['approval'], True, pause_after=1)
    assert job['status'] == 'paused'
    assert job['remaining'] == 1
    reloaded = Manager(manager.root)
    outcome = reloaded.job(job['id'])
    assert len(outcome['results']) == 1
    complete = reloaded.resume(job['id'])
    assert complete['status'] == 'complete'
    assert complete['remaining'] == 0
    assert reloaded.resume(job['id']) == complete
    assert reloaded.execute(p['plan'], p['approval'], True) == complete
    assert len(reloaded.assets()) == 4


def test_response_loss_reconcile_does_not_repeat_saved_file(manager):
    p = preview(manager)
    first = manager.execute(p['plan'], p['approval'], True)
    second = Manager(manager.root).execute(p['plan'], p['approval'], True)
    assert first == second
    assert len(manager.assets()) == 3


def test_version_conflict_does_not_overwrite_or_grant_rights(manager):
    a = manager.assets()[0]
    manager.review(a['id'], a['version'], 'archived')
    with pytest.raises(Conflict):
        manager.review(a['id'], a['version'], 'approved')
    updated = next(r for r in manager.assets() if r['id'] == a['id'])
    assert updated['status'] == 'archived'
    assert updated['rights'] == a['rights']


def test_checkpoint_contains_files_and_isolated_recovery_changes_nothing(manager):
    key = manager.snapshot()
    p = preview(manager)
    manager.execute(p['plan'], p['approval'], True)
    current = manager.assets()
    copy = manager.restore_copy(key)
    assert copy['live_changes'] == 0
    assert len(copy['records']) == 2
    assert manager.assets() == current
    assert all(hashlib.sha256(base64.b64decode(r['content'])).hexdigest() == r['digest'] for r in copy['records'])


def test_csv_formula_and_filtered_export(manager):
    p = preview(manager, [image('=1+1.png')])
    manager.execute(p['plan'], p['approval'], True)
    assert "'=1+1.png" in manager.export()
    assert '=1+1.png' not in manager.export('approved')


def test_reject_invalid_and_duplicate_selections(manager):
    with pytest.raises(ValueError):
        manager.scan([{'name': 'a.png', 'content': 'invalid'}])
    s = manager.scan([manager.seed()[0]])
    with pytest.raises(ValueError):
        manager.preview(s, ['0'])
    s = manager.scan([image()])
    with pytest.raises(ValueError):
        manager.preview(s, ['0', '0'])


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path)
    app.config['TESTING'] = True
    return app.test_client()


def request(client, method, url, **kwargs):
    return client.open(url, method=method, base_url='http://localhost', **kwargs)


def test_loopback_csrf_origin_and_default_no_live(client):
    assert client.get('/').status_code == 200  # test client's localhost
    assert request(client, 'POST', '/api/checkpoints', json={}).status_code == 403
    with client.session_transaction() as session:
        token = session['csrf']
    assert request(client, 'POST', '/api/checkpoints', json={}, headers={'X-Manager-CSRF': token, 'Origin': 'https://evil.example'}).status_code == 403
    assert client.get('/api/state', base_url='http://evil.example').status_code == 403
    assert request(client, 'GET', '/api/state').json['mode'] == 'synthetic'
    assert request(client, 'POST', '/api/live', json={}).status_code in (403, 404)


def test_full_browser_api_workflow(client):
    request(client, 'GET', '/')
    with client.session_transaction() as session:
        token = session['csrf']
    headers = {'X-Manager-CSRF': token}
    files = request(client, 'GET', '/api/demo-intake').json
    scan = request(client, 'POST', '/api/scan', json=files, headers=headers).json
    assert scan['items'][0]['duplicate']
    p = request(client, 'POST', '/api/preview', json={'scan': scan, 'selected': ['1']}, headers=headers).json
    result = request(client, 'POST', '/api/execute', json={**p, 'confirm': True}, headers=headers)
    assert result.status_code == 200
    assert result.json['status'] == 'complete'
    assert request(client, 'GET', '/api/jobs/' + result.json['id']).json['results'] == result.json['results']
    key = request(client, 'POST', '/api/checkpoints', json={}, headers=headers).json['id']
    assert request(client, 'GET', '/api/checkpoints/' + key + '/rehearse').json['live_changes'] == 0
    assert request(client, 'GET', '/api/export').mimetype == 'text/csv'


def test_manager_script_packaged_and_served(tmp_path):
    from manager.app import create_app
    client = create_app(tmp_path).test_client()
    response = client.get('/static-maintenance.js')
    assert response.status_code == 200
    assert b'const maintenance' in response.data
    assert response.mimetype == 'text/javascript'
