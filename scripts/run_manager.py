#!/usr/bin/env python3
"""Run the synthetic Manager on loopback. State is explicit and local."""
import argparse
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from manager.app import create_app

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--state-dir', required=True, help='Local synthetic state directory')
    parser.add_argument('--port', type=int, default=5099)
    args = parser.parse_args()
    create_app(args.state_dir).run(host='127.0.0.1', port=args.port, debug=False, use_reloader=False)
