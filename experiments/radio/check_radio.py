# SPDX-License-Identifier: GPL-2.0-only
"""Read-only checks on trusted local source or extracted system_ext directories."""
import argparse
from pathlib import Path
import xml.etree.ElementTree as ET


IMS = 'org.codeaurora.ims'
QTI = 'com.qualcomm.qti.telephonyservice'
GRANTS = {'android.permission.' + suffix for suffix in (
    'INTERACT_ACROSS_USERS', 'MODIFY_PHONE_STATE', 'READ_PRECISE_PHONE_STATE',
    'READ_PRIVILEGED_PHONE_STATE', 'SUBSTITUTE_NOTIFICATION_APP_NAME', 'WRITE_SECURE_SETTINGS',
)}
# The release of 23 December 2026 has this entry as well. It is allowed here and not needed, because the app
# there is signed with the platform key (docs/boot-loop.md, second cause).
QTI_GRANT = {QTI: {'android.permission.MODIFY_AUDIO_ROUTING'}}
PROPERTIES = {
    'ro.telephony.default_network': '26',
    'ro.audio.ihaladaptervendorextension_enabled': 'true',
}
SERVICE = [
    'service qtiaudiohalvendorextn /system_ext/bin/qtiaudiohalvendorextn',
    'interface aidl android.media.audio.IHalAdapterVendorExtension/default',
    'class hal', 'user system', 'group system',
]
FILES = (
    'priv-app/ims/ims.apk', 'lib64/libimscamera_jni.so', 'lib64/libimsmedia_jni.so',
    'app/QtiTelephonyService/QtiTelephonyService.apk',
    'bin/qtiaudiohalvendorextn', 'lib64/libaudiohalvendorextn.so',
    'overlay/Pdx256ImsMmTelOverlay.apk', 'overlay/Pdx256VoLteFrameworkOverlay.apk',
    'overlay/Pdx256VoLteCarrierOverlay.apk',
)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def regular(root, relative):
    path = root / relative
    require(path.resolve() == path.absolute() and path.is_file() and path.stat().st_size > 0,
            f'Missing, empty or linked input {relative}')
    return path


def xml(root, relative):
    path = regular(root, relative)
    require(path.stat().st_size <= 2 << 20, 'Oversize XML')
    return ET.parse(path).getroot()


def carrier_config(root):
    """Check the uncompiled source tree before considering the replacement RRO."""
    vendor = Path('res/xml/vendor.xml')
    require(list(root.glob('res/xml*/vendor.xml')) == [root / vendor],
            'Expected a single default vendor resource')
    node = xml(root, vendor)
    require(node.tag == 'carrier_config_list' and not node.attrib and not len(node)
            and not (node.text or '').strip(), 'Vendor list already populated or unexpected')


def rule(root, relative, outer, group, package, leaf, key, expected, optional=None):
    """Exactly one block for the package, and at most those of `optional` beside it."""
    node = xml(root, relative)
    wanted = {package: expected}
    if len(node) > 1:
        wanted.update(optional or {})
    require(node.tag == outer and not node.attrib and len(node) == len(wanted), relative)
    require({block.get('package') for block in node} == set(wanted), relative)
    for block in node:
        names = wanted[block.get('package')]
        require(block.tag == group and set(block.attrib) == {'package'}, relative)
        require(len(block) == len(names) and
                all(n.tag == leaf and set(n.attrib) == {key} and not len(n) for n in block)
                and {n.get(key) for n in block} == names, relative)


def system_ext(root):
    """Check the complete experimental layout, including the opt-in carrier RRO."""
    for relative in FILES:
        regular(root, relative)
    for relative in ('priv-app/QtiTelephonyService', 'etc/permissions/pdx256-qti-audio-privapp.xml',
                     'overlay/config/config.xml'):
        path = root / relative
        require(not path.exists() and not path.is_symlink(), f'Unexpected {relative}')
    rule(root, 'etc/permissions/pdx256-ims-privapp.xml', 'permissions',
         'privapp-permissions', IMS, 'permission', 'name', GRANTS, QTI_GRANT)
    for name, package, types in [('ims', IMS, {'SYSTEM', 'FULL'}), ('qti-audio', QTI, {'SYSTEM'})]:
        rule(root, f'etc/sysconfig/pdx256-{name}-users.xml', 'config',
             'install-in-user-type', package, 'install-in', 'user-type', types)
    rc = regular(root, 'etc/init/qtiaudiohalvendorextn.rc').read_text(encoding='utf-8')
    lines = [' '.join(s.split()) for s in rc.splitlines() if s.strip() and not s.lstrip().startswith('#')]
    require(lines == SERVICE, 'Unexpected adapter service definition')
    prop = regular(root, 'etc/build.prop').read_text(encoding='utf-8')
    found = {}
    for raw in prop.splitlines():
        if raw.lstrip().startswith('#'):
            continue
        name, eq, value = raw.partition('=')
        key = name.strip().rstrip('?:+').strip()
        if key in PROPERTIES:
            require(key == name.strip() and eq and key not in found, f'Ambiguous {key}')
            found[key] = value.strip()
    require(found == PROPERTIES, 'Missing or conflicting radio defaults')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group(required=True)
    args.add_argument('--carrier-config', type=Path, help='CarrierConfig source root')
    args.add_argument('--system-ext', type=Path, help='Root of extracted experimental system_ext')
    opts = parser.parse_args()
    try:
        if opts.carrier_config:
            carrier_config(opts.carrier_config.resolve(strict=True))
            print('Source check passed. Review compiled resources and overlays separately.')
        else:
            system_ext(opts.system_ext.resolve(strict=True))
            print('Layout check passed. Binary contents, signing, policy and runtime remain unverified.')
    except (ValueError, ET.ParseError, OSError) as error:
        parser.exit(1, f'Check failed. {error}\n')
