# SPDX-License-Identifier: Apache-2.0
"""Add a device-wide, three-choice modem LOW preference to Lineage 23.2.

The overlay is relative to packages/apps/Settings. The existing global key
preserves old off/on settings. Neither inflation nor refresh writes a value.
The dashboard inflates XML for keys outside its partial Catalyst hierarchy.
The app keeps XML-bound BasePreferenceControllers through proguard.flags.
"""
from hashlib import sha256
from pathlib import Path
import re
import xml.etree.ElementTree as ET

PROJECT = 'packages/apps/Settings'
KEY = 'pdx256_low30_enabled'
CONTROLLER = 'com.android.settings.network.Pdx256Low30PreferenceController'
SCREEN = 'res/xml/network_provider_internet.xml'
NETWORK = 'src/com/android/settings/network/'
INPUTS = (
    SCREEN,
    'AndroidManifest.xml',
    'Android.bp',
    NETWORK + 'NetworkDashboardFragment.java',
    NETWORK + 'NetworkDashboardScreen.kt',
    'src/com/android/settings/core/BasePreferenceController.java',
    'proguard.flags',
)
OUTPUTS = (SCREEN, 'res/values/pdx256_low30.xml', NETWORK + 'Pdx256Low30PreferenceController.java')
_ANDROID = '{http://schemas.android.com/apk/res/android}'
_APP = '{http://schemas.android.com/apk/res-auto}'

_STRINGS = """<?xml version="1.0" encoding="utf-8"?>
<!-- SPDX-License-Identifier: Apache-2.0 -->
<resources>
    <string name="pdx256_low30_title">Modem LOW hint</string>
    <string name="pdx256_low30_stock">Stock</string>
    <string name="pdx256_low30_delay">30-second delay</string>
    <string name="pdx256_low30_suppress">Suppress LOW</string>
    <string name="pdx256_low30_stock_summary">Stock · Tell the modem when Android expects less data.</string>
    <string name="pdx256_low30_delay_summary">30-second delay · Wait before sending LOW. Waking the screen cancels the delay.</string>
    <string name="pdx256_low30_suppress_summary">Suppress LOW · Withhold the hint while idle. This may use more battery.</string>
    <string-array name="pdx256_low30_entries">
        <item>@string/pdx256_low30_stock</item>
        <item>@string/pdx256_low30_delay</item>
        <item>@string/pdx256_low30_suppress</item>
    </string-array>
    <string-array name="pdx256_low30_values" translatable="false">
        <item>0</item>
        <item>1</item>
        <item>2</item>
    </string-array>
</resources>
"""

# Keep the list hidden until its controller checks the product, user and policy.
_LIST = f"""
    <androidx.preference.ListPreference
        android:key="{KEY}"
        android:title="@string/pdx256_low30_title"
        android:dialogTitle="@string/pdx256_low30_title"
        android:entries="@array/pdx256_low30_entries"
        android:entryValues="@array/pdx256_low30_values"
        android:icon="@drawable/ic_settings_data_usage"
        android:order="35"
        android:persistent="false"
        settings:isPreferenceVisible="false"
        settings:controller="{CONTROLLER}" />
"""

_JAVA = """// SPDX-License-Identifier: Apache-2.0
package com.android.settings.network;

import android.content.ContentResolver;
import android.content.Context;
import android.os.Build;
import android.os.UserHandle;
import android.os.UserManager;
import android.provider.Settings;

import androidx.preference.ListPreference;
import androidx.preference.Preference;

import com.android.settings.R;
import com.android.settings.core.BasePreferenceController;

/** The two phone monitors share this preference. Telephony handles all radio events. */
public final class Pdx256Low30PreferenceController extends BasePreferenceController
        implements Preference.OnPreferenceChangeListener {
    private static final String KEY = "@KEY@";
    private static final String STOCK = "0";
    private static final String DELAY = "1";
    private static final String SUPPRESS = "2";

    public Pdx256Low30PreferenceController(Context context) {
        super(context, KEY);
    }

    @Override
    public int getAvailabilityStatus() {
        if (!"lineage_pdx256_r42".equals(Build.PRODUCT)
                || !"pdx256_r42".equals(Build.DEVICE) || !"XQ-FS72".equals(Build.MODEL)) {
            return UNSUPPORTED_ON_DEVICE;
        }
        try {
            final UserManager users = mContext.getSystemService(UserManager.class);
            if (UserHandle.myUserId() == UserHandle.USER_SYSTEM
                    && mContext.getUserId() == UserHandle.USER_SYSTEM
                    && users != null && users.isAdminUser()
                    && !users.hasUserRestriction(UserManager.DISALLOW_CONFIG_MOBILE_NETWORKS)) {
                return AVAILABLE_UNSEARCHABLE;
            }
        } catch (RuntimeException unavailable) {
            return DISABLED_FOR_USER;
        }
        return DISABLED_FOR_USER;
    }

    private String readMode() {
        try {
            String value = Settings.Global.getString(mContext.getContentResolver(), KEY);
            return DELAY.equals(value) || SUPPRESS.equals(value) ? value : STOCK;
        } catch (RuntimeException unavailable) {
            return STOCK;
        }
    }

    private static void display(ListPreference list, String mode) {
        list.setValue(mode);
        list.setSummary(DELAY.equals(mode) ? R.string.pdx256_low30_delay_summary
                : SUPPRESS.equals(mode) ? R.string.pdx256_low30_suppress_summary
                : R.string.pdx256_low30_stock_summary);
    }

    @Override
    public void updateState(Preference preference) {
        if (preference instanceof ListPreference && KEY.equals(preference.getKey())
                && getAvailabilityStatus() == AVAILABLE_UNSEARCHABLE) {
            display((ListPreference) preference, readMode());
        }
    }

    @Override
    public boolean onPreferenceChange(Preference preference, Object newValue) {
        // A policy or user change may have occurred with the dialog open.
        if (!(preference instanceof ListPreference) || !KEY.equals(preference.getKey())
                || getAvailabilityStatus() != AVAILABLE_UNSEARCHABLE) return false;
        if (!STOCK.equals(newValue) && !DELAY.equals(newValue) && !SUPPRESS.equals(newValue)) {
            return false;
        }
        String mode = (String) newValue;
        try {
            ContentResolver resolver = mContext.getContentResolver();
            if (!Settings.Global.putInt(resolver, KEY, Integer.parseInt(mode))
                    || !mode.equals(Settings.Global.getString(resolver, KEY))) {
                return false;
            }
        } catch (RuntimeException unavailable) {
            return false;
        }
        display((ListPreference) preference, mode);
        return true;
    }

    @Override
    public boolean isSliceable() {
        return false;
    }

    @Override
    public int getSliceHighlightMenuRes() {
        return R.string.menu_key_network;
    }
}
"""


class SettingsMismatch(ValueError):
    """Diagnostic restricted to fixed source checks and known relative filenames."""


def _check_source(src: dict) -> None:
    manifest = ET.fromstring(src['AndroidManifest.xml'])
    if not any(e.get(_ANDROID + 'name') == 'android.permission.WRITE_SECURE_SETTINGS'
               for e in manifest.findall('uses-permission')):
        raise SettingsMismatch('Settings does not declare the required existing write permission')
    bp = src['Android.bp']
    if not all(x in bp for x in ('"Settings-core"', '"src/**/*.java"', '"res"', '"Settings"')):
        raise SettingsMismatch('Unrecognized Settings source or resource layout')
    if not re.search(r'return\s+R\.xml\.network_provider_internet\s*;', src[INPUTS[3]]):
        raise SettingsMismatch('NetworkDashboardFragment no longer selects the expected XML')
    if not re.search(r'override\s+fun\s+hasCompleteHierarchy\s*\(\s*\)\s*=\s*false\b',
                     src[INPUTS[4]]):
        raise SettingsMismatch('Review the Settings screen hierarchy before adding an XML controller')
    if not all(x in src[INPUTS[5]] for x in ('class BasePreferenceController',
                                              'getAvailabilityStatus(', 'getPreferenceKey(',
                                              'AVAILABLE_UNSEARCHABLE', 'DISABLED_FOR_USER',
                                              'UNSUPPORTED_ON_DEVICE')):
        raise SettingsMismatch('Unrecognized Settings controller API')
    if not (re.search(r'proguard_flags_files\s*:\s*\[\s*"proguard\.flags"', bp)
            and re.search(r'(?m)^\s*-keep\s+class\s+\*\s+extends\s+'
                          r'com\.android\.settings\.core\.BasePreferenceController\s*'
                          r'\{\s*\*;\s*\}', src[INPUTS[6]])):
        raise SettingsMismatch('Missing retention rule for XML-bound preference controllers')


def _screen(source: str) -> str:
    root = ET.fromstring(source)
    if (root.tag != 'PreferenceScreen'
            or root.get(_ANDROID + 'key') != 'network_provider_and_internet_screen'
            or not any(e.get(_APP + 'controller') for e in root)):
        raise SettingsMismatch('Unrecognized Network & internet preference screen')
    if KEY in source or CONTROLLER in source:
        raise SettingsMismatch('A LOW controller is already present in Network & internet')
    # Preserve upstream formatting, XML declaration and comments byte for byte.
    before, end, tail = source.rpartition('</PreferenceScreen>')
    if not end:
        raise SettingsMismatch('Missing preference screen closing tag')
    result = before + _LIST.replace('\n', '\r\n' if '\r\n' in source else '\n') + end + tail
    inserted = [e for e in ET.fromstring(result) if e.get(_ANDROID + 'key') == KEY]
    if len(inserted) != 1 or inserted[0].get(_APP + 'controller') != CONTROLLER:
        raise SettingsMismatch('Could not bind the LOW list')
    return result


def stage(top: Path, out: Path, default_on: bool = False) -> dict:
    """Validate the local checkout and write only three overlay files to a fresh directory."""
    if type(default_on) is not bool:
        raise TypeError('default_on must be a bool')
    if default_on:
        raise SettingsMismatch('The only supported default is Stock')
    project = (Path(top) / PROJECT).resolve(strict=True)
    out = Path(out)
    if out.is_symlink() or out.resolve().is_relative_to(project):
        raise SettingsMismatch('Use a private output directory separate from the Settings project')
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise SettingsMismatch('Settings overlay must be absent or empty')
    for name in OUTPUTS[1:]:
        if (project / name).exists() or (project / name).is_symlink():
            raise SettingsMismatch('Settings input already contains ' + name)
    src = {name: (project / name).read_bytes().decode('utf-8') for name in INPUTS}
    _check_source(src)
    generated = {
        SCREEN: _screen(src[SCREEN]),
        OUTPUTS[1]: _STRINGS,
        OUTPUTS[2]: _JAVA.replace('@KEY@', KEY),
    }
    ET.fromstring(generated[OUTPUTS[1]])
    for name, contents in generated.items():
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream:
            stream.write(contents.encode('utf-8'))
    return {
        'key': KEY, 'default_on': default_on, 'visible_title': 'Modem LOW hint',
        'default_mode': 'stock', 'values': {'0': 'stock', '1': 'delay', '2': 'suppress'},
        'screen': 'Network & internet', 'controller': CONTROLLER,
        'input_sha256': {k: sha256(v.encode('utf-8')).hexdigest() for k, v in src.items()},
        'output_sha256': {k: sha256(v.encode('utf-8')).hexdigest() for k, v in generated.items()},
    }
