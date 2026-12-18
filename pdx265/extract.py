"""Select, verify and copy .265 factory files to a new private work area."""
import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from importlib import resources
from pathlib import Path

from . import elfdeps, ext4, manifest, sony
from .sony import check

BASE = Path.home() / 'xperia-265'
FACTORY = 'XQ-FS72_Customized_TW_71.1.A.2.265'
SIN = 'super' + sony.SUFFIX
REPORT = 'pdx256-blobs-r11-report.json'
DEFAULT_GROUPS = ('camera-libs', 'ims-native', 'vendor-audio-includes')
GIB = 1 << 30


def load(name):
    return json.loads(resources.files(__package__).joinpath(name + '.json').read_bytes())


def selection(groups, requested=None):
    """Only published regular-file paths. Fail before opening factory input."""
    if requested:
        unknown = set(requested).difference(groups)
        check(not unknown, 'Unknown groups: ' + ', '.join(sorted(unknown)))
    flat = {}
    for group, items in groups.items():
        check(re.fullmatch(r'[a-z0-9-]+', group) and items, 'Invalid selection group')
        for path in items:
            check(re.fullmatch(r'/(vendor|product|system|system_ext)/[A-Za-z0-9_./@+\-]+', path)
                  and not set(path.split('/')[1:]).intersection(('', '.', '..'))
                  and path not in flat, 'Invalid or repeated path: ' + path)
            check(path.startswith('/vendor/') == group.startswith('vendor-'), 'Wrong reference group')
            flat[path] = group
    selected = {p: g for p, g in flat.items() if not requested or g in requested}
    check(selected, 'Nothing selected')
    return selected


def regular(path):
    return not path.is_symlink() and path.is_file()


def choose(base, source, images, pins):
    if source is not None:
        return 'sin', source.expanduser().resolve()
    if images is not None:
        return 'images', images.expanduser().resolve()
    for path in [base / 'local-images', *sorted(base.glob('pdx256-*/local-images'))]:
        if path.is_symlink() or path.parent.is_symlink() or not path.is_dir():
            continue
        def present(part):
            image = path / (part + '.img')
            return regular(image) and image.stat().st_size == pins[part]['bytes']
        if all(present(part) for part in pins):
            return 'images', path.resolve()
    return 'sin', (base / FACTORY).resolve()


def safe_parent(parent, source):
    parent = parent.expanduser().resolve()
    check(not parent.is_relative_to(source), 'Choose --output outside the input directory')
    for directory in (parent, *parent.parents):
        check(not any(os.path.lexists(directory / marker) for marker in ('.git', '.repo')),
              'Choose --output outside Git and Android checkouts')
    parent.mkdir(parents=True, exist_ok=True)
    return parent


def setup_images(mode, source, scratch, pins):
    if mode == 'images':
        return source
    archive = source / SIN
    check(regular(archive), 'Missing ' + str(archive) + '. Set --source to the .265 TW folder.')
    layout, _ = sony.baseline(archive)
    for part, pin in pins.items():
        check(layout['partitions'][part + '_a']['size'] == pin['bytes'], 'Wrong size for ' + part)
    print('Streaming Sony super into temporary images. No mount or phone access.', flush=True)
    count = sony.from_super(archive, layout, scratch, pins)
    print('Read', count, 'sparse segments.', flush=True)
    return scratch


def verify_image(path, pin, stack):
    check(regular(path), 'Missing regular partition file ' + path.name)
    handle = stack.enter_context(path.open('rb'))
    before = os.fstat(handle.fileno())
    check(before.st_size == pin['bytes'], 'Size mismatch for ' + path.name)
    actual = hashlib.file_digest(handle, 'sha256').hexdigest()
    check(actual == pin['sha256'], 'SHA-256 mismatch for ' + path.name +
          '. Use the original .265 TW package with --source.')
    handle.seek(0)
    return handle, before


def stat_id(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def read_metadata(dest, length):
    # Limit inspection work. Extraction and hashing always cover the full file.
    if dest.suffix == '.apk':
        return {'apk': manifest.inspect_apk(dest)}
    if dest.suffix == '.jar':
        with zipfile.ZipFile(dest) as archive:
            count = sum(bool(re.fullmatch(r'classes[0-9]*\.dex', n)) for n in archive.namelist())
            return {'jar_dex_count': count}
    if dest.suffix == '.xml' and length <= 2 << 20:
        data = dest.read_bytes()
        check(b'<!DOCTYPE' not in data and b'<!ENTITY' not in data, 'Unexpected XML declaration')
        root = ET.fromstring(data)
        libs = [{'name': row.get('name'), 'file': row.get('file')}
                for row in root.findall('library') if row.get('file')]
        includes = [row.get('href') for row in root.iter() if row.get('href')]
        result = {'xml_root': root.tag}
        if libs:
            result['framework_libraries'] = libs
        if includes:
            result['includes'] = includes
        return result
    with dest.open('rb') as f:
        if f.read(4) != b'\x7fELF':
            return {}
    check(length <= 128 << 20, 'ELF exceeds analysis cap')
    deps = elfdeps.needed(dest.read_bytes())
    check(deps is not None, 'Unsupported ELF encoding')
    return {'needed': deps}


def copy_file(private, fs, node, path, group):
    dest = private / path[1:]
    dest.parent.mkdir(parents=True, exist_ok=True)
    sha = hashlib.sha256()
    with dest.open('xb') as output:
        for chunk in fs.chunks(node):
            output.write(chunk)
            sha.update(chunk)
    length = fs.length(node)
    check(dest.stat().st_size == length and sony.digest(dest) == sha.hexdigest(),
          'Extracted file failed verification: ' + path)
    result = {'group': group, 'bytes': length, 'sha256': sha.hexdigest(),
              'original_mode': format(ext4._u16(node, 0) & 0o7777, '04o')}
    try:
        result.update(read_metadata(dest, length))
    except (ValueError, ET.ParseError, zipfile.BadZipFile, struct.error, EOFError):
        result['metadata_warning'] = 'File copied and verified. Metadata requires review.'
    return result


def extract_files(images, pins, selected, private):
    result = {}
    with contextlib.ExitStack() as stack:
        handles = []
        queue = []
        for part, pin in sorted(pins.items()):
            print('Checking .265 SHA-256 and locating files |', part, flush=True)
            handle, before = verify_image(images / (part + '.img'), pin, stack)
            handles.append((handle, before))
            fs = ext4.Image(handle)
            # A system-as-root image has an actual /system directory. A
            # traditional system.img exposes that directory's contents at /.
            if part == 'system':
                regulars = {p: n for p, n in fs.walk('') if stat.S_ISREG(ext4._u16(n, 0))}
                prefix = '' if any(p.startswith('/system/') for p in regulars) else '/system'
                nodes = {prefix + p: n for p, n in regulars.items() if prefix + p in selected}
            else:
                nodes = {p: n for p, n in fs.walk('/' + part)
                         if p in selected and stat.S_ISREG(ext4._u16(n, 0))}
            for path, group in sorted(selected.items()):
                if path.startswith('/' + part + '/'):
                    check(path in nodes, 'Missing regular file: ' + path)
                    queue.append((fs, nodes[path], path, group))
        check(len(queue) == len(selected), 'Missing selected partition')
        total = sum(fs.length(node) for fs, node, _, _ in queue)
        check(shutil.disk_usage(private).free >= total + (256 << 20),
              'Not enough free space for the selected files')
        print('Copying', len(queue), 'files |', round(total / 1048576, 1), 'MiB', flush=True)
        for i, (fs, node, path, group) in enumerate(queue, 1):
            result[path] = copy_file(private, fs, node, path, group)
            if i % 20 == 0 or i == len(queue):
                print('Verified', i, '/', len(queue), flush=True)
        for handle, before in handles:
            check(stat_id(os.fstat(handle.fileno())) == stat_id(before),
                  'A partition changed during extraction')
    return result


def write_review(stage, records, pins, mode):
    # These are review candidates only. Do not include them in the product automatically.
    lines = ['# XQ-FS72 .265 candidate paths only. Keep vendor entries as references.']
    for group in sorted({v['group'] for v in records.values()}):
        lines.extend(['', '# ' + group])
        lines.extend(p[1:] for p, info in records.items() if info['group'] == group)
    (stage / 'candidates.txt').write_text('\n'.join(lines) + '\n')
    (stage / 'SHA256SUMS').write_text(''.join(
        row['sha256'] + '  private' + path + '\n' for path, row in records.items()))
    counts = {group: sum(1 for row in records.values() if row['group'] == group)
              for group in sorted({v['group'] for v in records.values()})}
    result = {'kit': 'pdx256-blobs-r11', 'firmware': 'XQ-FS72 TW 71.1.A.2.265',
              'status': 'extracted', 'input': mode, 'verified_images': pins,
              'files_verified': len(records), 'groups': counts,
              'bytes': sum(r['bytes'] for r in records.values()),
              'metadata_warnings': sum('metadata_warning' in r for r in records.values()),
              'installable': False, 'files': records}
    (stage / REPORT).write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    return result


def run(base, output, source, images, selected, all_pins):
    pins = {k: all_pins[k] for k in sorted({p.split('/')[1] for p in selected})}
    mode, origin = choose(base, source, images, pins)
    if mode == 'sin':
        check(regular(origin / SIN), 'Missing ' + str(origin / SIN) +
              '. Pass --source /path/to/firmware or --images /path/to/local-images.')
    else:
        check(origin.is_dir(), 'Missing partition folder ' + str(origin))
    parent = safe_parent(output, origin)
    needed = (sum(entry['bytes'] for entry in pins.values()) + (4 << 20)) if mode == 'sin' else 0
    check(shutil.disk_usage(parent).free >= needed + (256 << 20),
          'Insufficient temporary space. Select a different --output parent.')
    print('Input |', mode, origin, flush=True)
    if needed:
        print('Temporary image space | %.2f GiB' % (needed / GIB), flush=True)
    run_dir = Path(tempfile.mkdtemp(prefix='pdx256-blobs-r11-', dir=parent))
    (run_dir / '.gitignore').write_text('*\n')
    print('Local workspace |', run_dir, flush=True)
    with tempfile.TemporaryDirectory(dir=run_dir, prefix='work-') as temp:
        tmp = Path(temp)
        stage = tmp / 'review'
        private = stage / 'private'
        private.mkdir(parents=True)
        image_folder = setup_images(mode, origin, tmp, pins)
        records = extract_files(image_folder, pins, selected, private)
        result = write_review(stage, records, pins, mode)
        stage.rename(run_dir / 'review')
    review = run_dir / 'review'
    print('Verified', len(records), 'files | metadata warnings', result['metadata_warnings'])
    print('Keep local |', review / 'private')
    print('Review before sharing |', review / REPORT)
    return review
