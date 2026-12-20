#!/usr/bin/env python3
"""Local comparison of two exact band_set_01.xml files. No device access."""
import argparse
import hashlib
from pathlib import Path
import stat
import sys
from xml.etree import ElementTree as ET

STOCK = (11487, '895731defe873653f810915bcc471b3106fac4e17732add558b1f400b252e3e5')
R1 = (11528, 'dc3b02ef3c9312286727fbd7ead91954785a759dde695e63f8e6f163bd2c4fe4')
TARGET = 'at_t_(us_retail_open_market)_us_b'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_local(path, expected):
    require(stat.S_ISREG(path.lstat().st_mode), 'Expected a regular file without a symlink.')
    size, digest = expected
    with path.open('rb') as source:
        content = source.read(size + 1)
    require(len(content) == size and hashlib.sha256(content).hexdigest() == digest,
            'Unexpected file. Check the .265 and R1 versions and argument order.')
    return content


def band_entry(group, kind, expected):
    entries = group.findall(kind)
    require(len(entries) == 1 and entries[0].attrib == {'base': 'none'},
            'Unexpected band declaration.')
    node = entries[0]
    # This policy represents each band by its zero-based index.
    values = ()
    if len(node):
        require(len(node) == 1 and node[0].tag == 'include' and not len(node[0]),
                'Unexpected band operation.')
        values = tuple(int(x) + 1 for x in (node[0].text or '').split())
    require(values == expected, 'Unexpected band set.')
    return node


def compare(stock, candidate):
    """Check every other element and attribute after normalizing the NSA entry."""
    roots = [ET.fromstring(blob) for blob in (stock, candidate)]
    for root, expected in zip(roots, ((), (5, 77))):
        lists = root.findall('initial/rf_band_list')
        groups = {node.get('name'): node for node in lists}
        require(len(lists) == len(groups) == 21 and TARGET in groups,
                'Unexpected list inventory.')
        group = groups[TARGET]
        band_entry(group, 'lte_bands', (2, 4, 5, 12, 66))
        band_entry(group, 'nr5g_sa_bands', ())
        band_entry(group, 'nr5g_nrdc_bands', ())
        nsa = band_entry(group, 'nr5g_nsa_bands', expected)
        # Only mutate parsed trees in memory. Preserve tails, attributes and order.
        del nsa[:]
        nsa.text = None
    require(ET.tostring(roots[0]) == ET.tostring(roots[1]), 'Unrelated XML changes.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    parser.add_argument('r1', type=Path)
    args = parser.parse_args()
    try:
        compare(read_local(args.stock, STOCK), read_local(args.r1, R1))
    except OSError:
        sys.exit('STOP | Could not read both local files.')
    except (ValueError, ET.ParseError) as exc:
        sys.exit(f'STOP | {exc}')
    print('Exact .265 TW and R1 files verified offline.')
    print('AT&T | NSA empty -> n5 n77 | LTE B2 B4 B5 B12 B66 unchanged | SA and NRDC empty')
    print('Other 20 lists and policy rules unchanged. No runtime or service check.')
