"""Bind a local image to an explicit source inventory without reading secrets."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path


def inventory(root):
    allowed = {'Dockerfile', '.dockerignore', 'requirements.txt', 'requirements-dev.txt', 'startup.sh'}
    patterns = ('src/**/*.py', 'scripts/**/*.py', 'templates/**/*.html', 'static/*.js',
                'static/logo.png', 'tests/test_*.py', 'tests/js/*.cjs',
                'manager/**/*.py', 'manager/**/*.html', 'manager/*.swift', 'manager/*.js')
    paths = {root/name for name in allowed}
    for pattern in patterns:
        paths.update(root.glob(pattern))
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(paths) if p.is_file() and '__pycache__' not in p.parts}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--image', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    source = inventory(root)
    image = json.loads(subprocess.check_output(['docker', 'image', 'inspect', args.image]))[0]
    result = {'baseline': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip(),
              'source_sha256': hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest(),
              'files': source, 'image_id': image['Id'],
              'architecture': image['Architecture'], 'os': image['Os'],
              'registry_digest': None, 'published': False,
              'note': 'Local development source plus inventory. Registry identity and hosted acceptance are separate.'}
    recorded = image.get('Config', {}).get('Labels', {}).get('org.proxima.source.sha256')
    if recorded and recorded != result['source_sha256']:
        raise RuntimeError('Source changed after the image was built. Build a new artifact.')
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2)+'\n')
    print(result['source_sha256'])


if __name__ == '__main__':
    main()
