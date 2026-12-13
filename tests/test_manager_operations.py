import csv
import io
import json
import time
from datetime import datetime, timezone
import pytest
from manager.service import Manager, Conflict


@pytest.fixture
def manager(tmp_path):
    manager = Manager(tmp_path)
    manager.seed()
    return manager


def apply(manager, action, ids, options=None):
    p = manager.maintenance_preview(action, ids, options)
    return manager.maintenance_execute(p['plan'], p['approval'], True)


def test_advanced_filters_and_legacy_csv_fields(manager):
    a, b = manager.assets()
    apply(manager, 'metadata', [a['id']], {'alt': 'People gather to share food.', 'tags': ['Community']})
    apply(manager, 'queue', [a['id']])
    today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    selected = manager.filtered_records({'category': 'Community', 'status': 'pending-review',
                                         'tag': 'Community', 'queued': True, 'after': today, 'before': today})
    assert [r['id'] for r in selected] == [a['id']]
    table = list(csv.DictReader(io.StringIO(manager.filtered_export({'tag': 'Community'}))))
    assert len(table) == 1
    assert table[0]['Alt Text'] == 'People gather to share food.'
    assert table[0]['Tags'] == 'Community'
    assert table[0]['HighResLocation'] == a['id'] + '/original'
    assert table[0]['Correction queue'] == 'True'
    assert manager.filtered_records({'query': a['name'].upper()})
    with pytest.raises(ValueError):
        manager.filtered_records({'after': 'invalid'})
    with pytest.raises(ValueError):
        manager.filtered_records({'after': '2030-01-01', 'before': '2020-01-01'})


def test_unknown_dates_do_not_satisfy_date_filter(manager):
    a = manager.assets()[0]
    m = manager.meta(a['id']);m['created_at'] = None
    with manager.connect() as con:
        con.execute('UPDATE metadata SET value=? WHERE id=?', (json.dumps(m), a['id']))
    assert a['id'] not in {r['id'] for r in manager.filtered_records({'after': '2000-01-01'})}
    assert len(manager.filtered_records()) == 2


def test_vocabulary_suggestions_promote_discard_and_scoped_removal(manager):
    ids = [a['id'] for a in manager.assets()]
    apply(manager, 'vocabulary', ids, {'tags': ['New tag'], 'mode': 'suggest'})
    assert manager.suggested_tags()['New tag'] == sorted(ids)
    assert 'New tag' not in manager.settings()['vocabulary']
    apply(manager, 'vocabulary', ids, {'tags': ['New tag'], 'mode': 'promote'})
    assert 'New tag' not in manager.suggested_tags()
    assert 'New tag' in manager.settings()['vocabulary']
    apply(manager, 'metadata', ids, {'tags': ['New tag']})
    with pytest.raises(ValueError, match='every image'):
        manager.maintenance_preview('vocabulary', [ids[0]], {'tags': ['New tag'], 'mode': 'remove'})
    apply(manager, 'vocabulary', ids, {'tags': ['New tag'], 'mode': 'remove'})
    assert 'New tag' not in manager.settings()['vocabulary']
    assert all(not a['metadata']['tags'] for a in manager.records())
    apply(manager, 'vocabulary', ids, {'tags': ['Proposed'], 'mode': 'suggest'})
    apply(manager, 'vocabulary', ids, {'tags': ['Proposed'], 'mode': 'discard'})
    assert 'Proposed' not in manager.suggested_tags()
    assert 'Proposed' not in manager.settings()['vocabulary']


def test_perceptual_candidates_and_keeper_merge_preserve_originals_and_hold_rights(manager):
    # Solid-color generated fixtures intentionally share a perceptual shape.
    groups = manager.duplicate_candidates()
    assert len(groups) == 1
    ids = [a['id'] for a in manager.assets()]
    apply(manager, 'metadata', [ids[0]], {'tags': ['Community'], 'alt': 'The keeper description stays.'})
    apply(manager, 'metadata', [ids[1]], {'tags': ['Outdoors']})
    apply(manager, 'rights', [ids[1]], {'rights': 'needs-review', 'evidence': 'Synthetic unresolved release'})
    before = {a['id']: a for a in manager.records()}
    with pytest.raises(ValueError, match='keeper'):
        manager.maintenance_preview('merge', ids, {})
    preview = manager.maintenance_preview('merge', ids, {'keeper': ids[0]})
    assert len(manager.assets()) == 2  # preview changes nothing
    receipt = manager.maintenance_execute(preview['plan'], preview['approval'], True)
    assert len(manager.assets()) == 1
    keeper = manager.records()[0]
    assert keeper['id'] == ids[0]
    assert keeper['metadata']['tags'] == ['Community', 'Outdoors']
    assert keeper['metadata']['alt'] == 'The keeper description stays.'
    assert keeper['rights'] == 'needs-review'
    assert keeper['content'] == before[ids[0]]['content']
    recovered = apply(manager, 'restore', [ids[1]])
    restored = next(a for a in manager.records() if a['id'] == ids[1])
    assert restored['content'] == before[ids[1]]['content']
    assert len(manager.restore_copy(receipt['checkpoint'])['records']) == 2


def test_queue_resolution_and_audit_filter_export(manager):
    ids = [a['id'] for a in manager.assets()]
    apply(manager, 'queue', ids)
    assert len(manager.filtered_records({'queued': True})) == 2
    apply(manager, 'resolve_queue', [ids[0]])
    assert [a['id'] for a in manager.filtered_records({'queued': 'true'})] == [ids[1]]
    assert len(manager.audit({'action': 'queue'})) == 1
    assert len(manager.audit({'image_id': ids[0]})) == 2
    assert manager.audit({'after': '2999-01-01'}) == []
    rows = list(csv.DictReader(io.StringIO(manager.audit_export({'action': 'resolve_queue'}))))
    assert len(rows) == 1
    assert rows[0]['Images'] == ids[0]
    assert rows[0]['Operator'] == 'Local demo administrator'


def test_check_set_preferences_and_due_notification(manager, monkeypatch):
    assert manager.due_status()['due']
    manager.save_settings(20, 12, ['health'])
    run = manager.run_checks()
    assert run['check_sets'] == ['health']
    assert 'scorecard' not in run
    assert not any(i['kind'] in ('unknown-age', 'aging-record', 'metadata-drift') for i in run['issues'])
    assert not manager.due_status()['due']
    now = time.time()
    monkeypatch.setattr(time, 'time', lambda: now + 13 * 3600)
    assert manager.due_status()['due']
    with pytest.raises(ValueError):
        manager.save_settings(20, 12, [])


def test_versioned_task_import_preserves_catalog_and_highlights_changed_records(manager):
    ids = manager.assets()
    task = {'schema': 'proxima.library.task.v1', 'title': 'Compare two photos', 'action': 'compare',
            'records': [{'id': a['id'], 'version': a['version']} for a in ids]}
    before = manager.assets()
    result = manager.import_task(task)
    assert result['catalog_changes'] == 0
    assert result['conflicts'] == []
    assert manager.assets() == before
    assert manager.import_task(task)['id'] == result['id']
    assert len(manager.tasks()) == 1
    manager.review(ids[0]['id'], ids[0]['version'], 'archived')
    assert manager.tasks()[0]['conflicts'] == [ids[0]['id']]
    result = manager.import_task(task)
    assert result['unchanged_ids'] == [ids[1]['id']]
    assert result['conflicts'][0]['reason'] == 'image changed'
    manager.finish_task(result['id'])
    assert manager.tasks()[0]['status'] == 'resolved'


@pytest.mark.parametrize('invalid', [None, {}, {'schema':'proxima.library.task.v1'},
    {'schema':'proxima.library.task.v1','title':'Bad','action':'delete','records':[]}])
def test_invalid_tasks_do_not_change_any_catalog_records(manager, invalid):
    before = manager.assets()
    with pytest.raises(ValueError):
        manager.import_task(invalid)
    assert manager.assets() == before


def test_actual_website_task_schema_uses_full_catalog_hash(manager):
    from manager.web_catalog import ManagerCatalog
    from src.catalog_contract import record_version
    a = manager.records()[0]
    record = ManagerCatalog(manager, manager.root / 'unused')._record(a, a['metadata'])
    payload = {'schema_version': 1, 'type': 'image-library-task', 'action': 'review', 'records': [{
        'id': a['id'], 'location': record['fields']['Location'], 'expected_status': a['status'],
        'expected_version': record_version(record['fields'])}], 'created_at': '2026-12-12T20:00:00Z'}
    before = manager.records()
    task = manager.import_task(payload)
    assert task['conflicts'] == []
    assert task['unchanged_ids'] == [a['id']]
    assert manager.tasks()[0]['records'][0]['version'] == a['version']
    assert manager.records() == before
    manager.review(a['id'], a['version'], 'archived')
    result = manager.import_task(payload)
    assert result['unchanged_ids'] == []
    assert result['conflicts'][0]['reason'] == 'image changed'
    assert manager.tasks()[0]['records'][0]['source_expected_version'] == payload['records'][0]['expected_version']
    assert manager.tasks()[0]['conflicts'] == [a['id']]


def test_operations_api_filters_audit_tasks_and_changes(tmp_path):
    from manager.app import create_app
    from manager.web_catalog import ManagerCatalog
    from src.catalog_contract import record_version
    app = create_app(tmp_path)
    app.config['TESTING'] = True
    client = app.test_client();client.get('/')
    with client.session_transaction() as session:
        headers = {'X-Manager-CSRF': session['csrf']}
    manager = app.extensions['manager']
    a = manager.records()[0]
    record = ManagerCatalog(manager, tmp_path / 'unused')._record(a, a['metadata'])
    task = {'schema_version': 1, 'type': 'image-library-task', 'action': 'review', 'records': [{
        'id': a['id'], 'location': record['fields']['Location'], 'expected_status': a['status'],
        'expected_version': record_version(record['fields'])}], 'created_at': '2026-12-12T20:00:00Z'}
    result = client.post('/api/tasks/import', json=task, headers=headers)
    assert result.status_code == 200
    assert result.json['unchanged_ids'] == [a['id']]
    assert client.get('/api/state').json['tasks'][0]['conflicts'] == []
    assert client.post('/api/tasks/' + result.json['id'] + '/resolve', json={}, headers=headers).json['catalog_changes'] == 0
    preview = client.post('/api/maintenance/preview', json={'action':'queue','ids':[a['id']]},headers=headers).json
    executed = client.post('/api/maintenance/execute', json={**preview,'confirm':True},headers=headers)
    assert executed.status_code == 200
    assert len(client.get('/api/catalog?queued=true').json['records']) == 1
    assert client.get('/api/catalog?status=archived').json['records'] == []
    assert len(client.get('/api/audit?action=queue').json['entries']) == 1
    assert client.get('/api/audit?action=restore').json['entries'] == []
    assert client.get('/api/audit/export?action=queue').mimetype == 'text/csv'
    assert client.get('/api/export?queued=true').data.count(b'pending-review') == 1
    state = client.get('/api/state').json
    assert state['due']['due']
    assert state['settings']['suggestions'] == {}
