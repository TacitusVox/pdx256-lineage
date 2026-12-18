"""Pack the local Bionic ARM64 userspace headers for Lineage recovery only.

Run at the checkout root. Print only the relative tarball path on stdout.
No host /usr/include, network, kernel source or changes to the device tree.
"""
import gzip
import hashlib
import os
from pathlib import Path
import sys
import tarfile
import tempfile

REQUIRED = {
    'asm/signal.h': b'asm-generic/signal.h',
    'asm/types.h': b'asm-generic/',
    'asm/byteorder.h': b'linux/byteorder/',
    'asm-generic/signal.h': b'SIG',
    'linux/fs.h': b'BLKSSZGET',
    'linux/kernel.h': b'#',
    'linux/types.h': b'__u',
    'linux/bsg.h': b'struct sg_io_v4',
    'scsi/scsi_bsg_ufs.h': b'struct ufs_bsg_request',
    'linux/compiler_types.h': b'linux/compiler.h',
    'linux/compiler.h': b'#',
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sources(tree):
    kernel = tree / 'bionic/libc/kernel'
    uapi = kernel / 'uapi'
    arch = uapi / 'asm-arm64/asm'
    android = kernel / 'android/uapi'
    result = {}
    for directory in (kernel, uapi, arch.parent, arch, android.parent, android):
        require(directory.is_dir() and not directory.is_symlink(),
                'Missing or linked Bionic directory ' + str(directory))
    for root in (uapi, arch, android):
        for file in sorted(root.rglob('*.h')):
            rel = file.relative_to(root)
            # The ordinary tree contains headers for multiple ABIs.
            if root == uapi and (rel.parts[0] == 'asm' or
                                 (rel.parts[0].startswith('asm-') and rel.parts[0] != 'asm-generic')):
                continue
            name = ('asm/' if root == arch else '') + rel.as_posix()
            if root == android and name in result:
                continue
            require(file.is_file() and not file.is_symlink() and file.resolve().is_relative_to(root.resolve()),
                    'Unexpected header path ' + str(file))
            require(name not in result, 'Duplicate header ' + name)
            result[name] = file
    for name, token in REQUIRED.items():
        require(name in result and token in result[name].read_bytes(),
                'Missing or incompatible Bionic header ' + name)
    return result


def digest(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def pack(tree, output):
    require(output in ('out', 'out-pdx256'), 'Expected a checkout-relative OUT_DIR')
    inputs = sources(tree)
    parent = tree / output
    cache = parent / 'pdx256-uapi'
    for folder in (parent, cache):
        require(not folder.is_symlink(), 'Linked output directory ' + str(folder))
        folder.mkdir(exist_ok=True)
    # The upstream prebuilt rule has no explicit dependency on the archive.
    # Include its digest in the path so changed contents change the Ninja rule.
    with tempfile.NamedTemporaryFile(dir=cache, prefix='.packing-') as tmp:
        with gzip.GzipFile(filename='', fileobj=tmp, mode='wb', compresslevel=3, mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode='w|', format=tarfile.PAX_FORMAT) as tar:
                for name, file in sorted(inputs.items()):
                    entry = tarfile.TarInfo('usr/include/' + name)
                    entry.size = file.stat().st_size
                    entry.mode = 0o644
                    with file.open('rb') as source:
                        tar.addfile(entry, source)
        tmp.flush()
        checksum = digest(Path(tmp.name))
        dest = cache / ('arm64-' + checksum + '.tar.gz')
        try:
            os.link(tmp.name, dest)
            action = 'created'
        except FileExistsError:
            require(not dest.is_symlink() and dest.is_file() and digest(dest) == checksum,
                    'Existing header archive differs. No overwrite: ' + str(dest))
            action = 'reused'
    print('Recovery headers |', action, len(inputs), 'Bionic ARM64 UAPI headers |',
          checksum[:12], file=sys.stderr, flush=True)
    return dest.relative_to(tree).as_posix()


if __name__ == '__main__':
    try:
        if len(sys.argv) != 2:
            raise ValueError('Expected OUT_DIR')
        print(pack(Path.cwd(), sys.argv[1]))
    except (OSError, ValueError, tarfile.TarError) as exc:
        sys.exit('Recovery header error: ' + str(exc))
