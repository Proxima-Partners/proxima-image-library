#!/usr/bin/env python3
"""Build an unsigned dedicated Mac app with installed Swift/AppKit/WebKit."""
import argparse
import hashlib
import json
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def package(output, state, python):
    root = Path(__file__).resolve().parent.parent
    output = Path(output).resolve()
    if output.exists():
        raise ValueError('Choose a new output path; an existing package will not be overwritten.')
    swift = Path('/usr/bin/swiftc')
    if not swift.exists():
        raise ValueError('The installed Swift compiler is required. No compiler was installed.')
    executable = output / 'Contents/MacOS/ImageLibraryManager'
    resources = output / 'Contents/Resources'
    executable.parent.mkdir(parents=True)
    resources.mkdir()
    application = resources / 'application'
    application.mkdir()
    files = set(root.glob('manager/*.py')) | set(root.glob('manager/*.js')) | set(root.glob('manager/templates/*.html')) | set(root.glob('src/*.py'))
    files.add(root / 'scripts/run_manager.py')
    manifest = {}
    for source in sorted(files):
        if source.is_symlink() or not source.resolve().is_relative_to(root):
            raise ValueError('Package source must be a regular file in this checkout.')
        relative = source.relative_to(root)
        target = application / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        manifest[str(relative)] = hashlib.sha256(target.read_bytes()).hexdigest()
    (resources / 'source-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    with tempfile.TemporaryDirectory(prefix='proxima-manager-swift-') as temporary:
        snapshot = Path(temporary) / 'ManagerWindow.swift'
        shutil.copyfile(root / 'manager/ManagerWindow.swift', snapshot)
        subprocess.run([str(swift), '-module-cache-path', str(Path(temporary) / 'modules'),
                        str(snapshot), '-framework', 'Cocoa', '-framework', 'WebKit',
                        '-o', str(executable)], check=True)
    config = {'python': str(Path(python).expanduser().absolute()), 'runner': 'application/scripts/run_manager.py',
              'state': str(Path(state).resolve())}
    with (resources / 'launch.plist').open('wb') as file:
        plistlib.dump(config, file)
    info = {'CFBundleDisplayName': 'Image Library Manager (Demo)', 'CFBundleName': 'Image Library Manager',
            'CFBundleIdentifier': 'org.liveproxima.imagelibrary.manager.demo',
            'CFBundleExecutable': 'ImageLibraryManager', 'CFBundlePackageType': 'APPL',
            'CFBundleVersion': '1', 'NSHighResolutionCapable': True,
            'NSAppTransportSecurity': {'NSAllowsLocalNetworking': True}}
    with (output / 'Contents/Info.plist').open('wb') as file:
        plistlib.dump(info, file)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    parser.add_argument('--state-dir', required=True)
    parser.add_argument('--python', default=sys.executable)
    args = parser.parse_args()
    print(package(args.output, args.state_dir, args.python))
