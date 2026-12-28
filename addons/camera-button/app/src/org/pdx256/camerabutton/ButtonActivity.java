// SPDX-License-Identifier: GPL-2.0-only
package org.pdx256.camerabutton;

import android.app.Activity;
import android.os.Bundle;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

/** One page: the switch for the quick press, and where the rest is set. */
public class ButtonActivity extends Activity {
    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        int space = Math.round(20 * getResources().getDisplayMetrics().density);
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(space, space, space, space);

        Switch quick = new Switch(this);
        quick.setText(R.string.quick_press);
        quick.setTextSize(20);
        quick.setSaveEnabled(false);
        quick.setChecked(QuickPress.isOn(this));
        quick.setOnCheckedChangeListener((view, on) -> QuickPress.set(this, on));
        page.addView(quick);

        for (int about : new int[] {
                R.string.about_quick, R.string.about_hold, R.string.about_peek}) {
            TextView line = new TextView(this);
            line.setText(about);
            line.setTextSize(16);
            line.setPadding(0, space, 0, 0);
            page.addView(line);
        }

        ScrollView scroll = new ScrollView(this);
        scroll.addView(page);
        setContentView(scroll);
    }
}
