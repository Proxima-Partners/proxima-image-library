"""Build and validate one local candidate. No registry or hosting operations."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.local_release_receipt import inventory


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--receipt', required=True)
    parser.add_argument('--log', required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    source = inventory(root)
    digest = hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest()
    baseline = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
    command = ['docker', 'build', '--platform', 'linux/amd64', '--pull=false',
               '--build-arg', 'COMMIT_SHA='+baseline,
               '--build-arg', 'BUILD_ID=local-simplification-20261212',
               '--build-arg', 'SOURCE_SHA256='+digest]
    with open(args.log, 'w') as output:
        for target, tag in [('test', 'image-library:simplified-library-tests'),
                            ('runtime', 'image-library:simplified-local-candidate')]:
            subprocess.run(command+['--target', target, '--tag', tag, '.'], cwd=root,
                           stdout=output, stderr=subprocess.STDOUT, check=True)
    if inventory(root) != source:
        raise RuntimeError('Source changed during validation. Build a new candidate.')
    subprocess.run([sys.executable, str(root/'scripts/local_release_receipt.py'),
                    '--image', 'image-library:simplified-local-candidate',
                    '--output', args.receipt], cwd=root, check=True)


if __name__ == '__main__':
    main()
