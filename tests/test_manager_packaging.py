import hashlib
import json
import plistlib
from pathlib import Path

from scripts import package_manager


def test_manager_package_embeds_only_source_and_survives_checkout_change(tmp_path, monkeypatch):
    source = tmp_path/'checkout'
    for path, content in {'manager/app.py': 'VERSION = 1', 'manager/templates/manager.html': '<h1>Manager</h1>',
                          'manager/static-maintenance.js': 'const version=1;',
                          'src/maintenance_helpers.py': '# shared helper',
                          'scripts/run_manager.py': '# local runner',
                          'manager/ManagerWindow.swift': '// native source',
                          '.env': 'PRIVATE=must-not-be-copied',
                          'manager/catalog.json': 'must-not-be-copied'}.items():
        target = source/path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    monkeypatch.setattr(package_manager, '__file__', str(source/'scripts/package_manager.py'))
    exists = Path.exists
    monkeypatch.setattr(Path, 'exists', lambda path: True if str(path) == '/usr/bin/swiftc' else exists(path))
    monkeypatch.setattr(package_manager.subprocess, 'run', lambda *args, **kwargs: None)
    result = package_manager.package(tmp_path/'Manager.app', tmp_path/'state', '/approved/venv/bin/python')
    resources = result/'Contents/Resources'
    config = plistlib.loads((resources/'launch.plist').read_bytes())
    assert config['runner'] == 'application/scripts/run_manager.py'
    assert config['python'] == '/approved/venv/bin/python'
    manifest = json.loads((resources/'source-manifest.json').read_text())
    assert set(manifest) == {'manager/app.py', 'manager/templates/manager.html', 'manager/static-maintenance.js',
                             'src/maintenance_helpers.py', 'scripts/run_manager.py'}
    (source/'manager/app.py').write_text('VERSION = 2')
    for path, digest in manifest.items():
        assert hashlib.sha256((resources/'application'/path).read_bytes()).hexdigest() == digest
    assert (resources/'application/manager/app.py').read_text() == 'VERSION = 1'
