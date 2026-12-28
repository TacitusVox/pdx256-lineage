// SPDX-License-Identifier: GPL-2.0-only
package org.pdx256.camerabutton;

import static android.content.pm.PackageManager.COMPONENT_ENABLED_STATE_DEFAULT;
import static android.content.pm.PackageManager.COMPONENT_ENABLED_STATE_DISABLED;
import static android.content.pm.PackageManager.DONT_KILL_APP;

import android.content.ComponentName;
import android.content.Context;

/**
 * Whether a quick press takes a screenshot. An app may not add a setting of its own to
 * Android's, and Android's core cannot read an app's files. But every app may switch its own
 * components on and off, and the core can ask for that, so one unused component is the setting.
 */
final class QuickPress {
    private static final ComponentName SETTING = new ComponentName(
            "org.pdx256.camerabutton", "org.pdx256.camerabutton.QuickPressOn");

    private QuickPress() {}

    static boolean isOn(Context context) {
        return context.getPackageManager().getComponentEnabledSetting(SETTING)
                != COMPONENT_ENABLED_STATE_DISABLED;
    }

    static void set(Context context, boolean on) {
        context.getPackageManager().setComponentEnabledSetting(SETTING,
                on ? COMPONENT_ENABLED_STATE_DEFAULT : COMPONENT_ENABLED_STATE_DISABLED,
                DONT_KILL_APP);
    }
}
