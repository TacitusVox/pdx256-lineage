"""Xperia 1 VII XQ-FS72 TW .265 local file extraction. No device or network access."""
import argparse
import os
from pathlib import Path
import struct
import sys
import tarfile


def main():
    if sys.version_info < (3, 11):
        sys.exit('Use Python 3.11 or later.')
    if not getattr(__loader__, 'archive', None):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.dont_write_bytecode = True
    from pdx265 import extract
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--extract', action='store_true', help='Extract into a private directory')
    action.add_argument('--list', action='store_true', help='Print the selection without reading firmware')
    action.add_argument('--self-test', action='store_true', help='Use synthetic test data only')
    src = parser.add_mutually_exclusive_group()
    src.add_argument('--source', type=Path, help='Folder containing original .265 super SIN')
    src.add_argument('--images', type=Path, help='Folder of retained factory partition .img files')
    parser.add_argument('--output', type=Path, default=extract.BASE, help='Parent of a new private run')
    groups = extract.load('selection')
    parser.add_argument('--groups', nargs='+', choices=list(groups), default=extract.DEFAULT_GROUPS,
                        help='Select file groups (default 11 new R1.1 candidates)')
    args = parser.parse_args()
    os.umask(0o077)
    if args.self_test:
        import unittest
        names = ['lp', 'elfdeps', 'manifest', 'extract']
        suite = unittest.defaultTestLoader.loadTestsFromNames(['pdx265.test_' + x for x in names])
        return int(not unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful())
    selected = extract.selection(groups, args.groups)
    print('XQ-FS72 TW .265 |', len(selected), 'selected files', flush=True)
    if not args.extract:
        if args.list:
            for path, group in selected.items():
                print(group, path)
        else:
            for group in groups:
                if group in selected.values():
                    print(group, len(groups[group]))
            print('Use --extract to read firmware, --list for file paths, --self-test for offline tests.')
        return 0
    if hasattr(os, 'nice'):
        try:
            os.nice(10)
        except OSError:
            print('Using default CPU priority.')
    extract.run(extract.BASE, args.output, args.source, args.images, selected, extract.load('pins'))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, EOFError, struct.error, tarfile.TarError, KeyError) as err:
        print('Stopped |', err, file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        print('Interrupted. No device operation.', file=sys.stderr)
        sys.exit(130)
