#!/usr/bin/env python3
"""Build an authoritative index from a reviewed complete offline inventory.

Input schema: {generation, complete: true, documents: {"slug.json": {...}},
              catalog_records: [{id, fields}], legacy_paths: []}.
Output is local only. This script never reads credentials or publishes content.
"""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from src.rights_index import RightsIndex,IndexUnavailable,MAX_TOTAL_BYTES


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory',type=Path,required=True)
    parser.add_argument('--source-generation',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.inventory.stat().st_size>MAX_TOTAL_BYTES:parser.error('Inventory exceeds byte limit')
    value=json.loads(args.inventory.read_bytes())
    if not isinstance(value,dict) or not isinstance(value.get('documents'),dict):parser.error('Invalid inventory')
    if value.get('generation')!=args.source_generation or value.get('complete') is not True:
        parser.error('Reviewed complete inventory generation must match')
    try:
        result=RightsIndex(args.output).rebuild(value['documents'].items(),args.source_generation,
                    complete=True,catalog_records=value.get('catalog_records',[]),legacy_paths=value.get('legacy_paths',[]))
    except (ValueError,TypeError) as error:parser.error(str(error))
    print(json.dumps({'schema':result['schema'],'generation':result['generation'],
                      'sidecars':len(result['sidecars']),'digest':result['digest'],'output':str(args.output)}))


if __name__=='__main__':main()
