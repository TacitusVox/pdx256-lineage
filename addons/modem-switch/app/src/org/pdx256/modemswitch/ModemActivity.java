// SPDX-License-Identifier: GPL-2.0-only
package org.pdx256.modemswitch;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.service.quicksettings.Tile;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

/** One page: the switch, the state, and what the phone cannot do while it is off. */
public class ModemActivity extends Activity {
    private Watch watch;
    private Switch power;
    private TextView state;
    private boolean showing;

    static PendingIntent open(Context context) {
        Intent page = new Intent(context, ModemActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        return PendingIntent.getActivity(context, 0, page, PendingIntent.FLAG_IMMUTABLE);
    }

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        watch = new Watch(this, this::show);

        int space = Math.round(20 * getResources().getDisplayMetrics().density);
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(space, space, space, space);

        power = new Switch(this);
        power.setText(R.string.switch_label);
        power.setTextSize(20);
        // A pulled switch reports no click, only the change.
        power.setOnCheckedChangeListener((view, on) -> {
            if (!showing) watch.ask(on);
        });
        page.addView(power);

        state = text(18, space);
        page.addView(state);
        for (int about : new int[] {
                R.string.about_off, R.string.about_tile, R.string.about_start, R.string.about_fault}) {
            TextView line = text(16, space);
            line.setText(about);
            page.addView(line);
        }

        ScrollView scroll = new ScrollView(this);
        scroll.addView(page);
        setContentView(scroll);
    }

    private TextView text(int size, int above) {
        TextView view = new TextView(this);
        view.setTextSize(size);
        view.setPadding(0, above, 0, 0);
        return view;
    }

    @Override
    protected void onStart() {
        super.onStart();
        watch.start();
    }

    @Override
    protected void onStop() {
        watch.stop();
        super.onStop();
    }

    private void show(State now, String text) {
        state.setText(text);
        showing = true;
        power.setEnabled(now.tile != Tile.STATE_UNAVAILABLE);
        power.setChecked(now.tile == Tile.STATE_ACTIVE || now == State.SWITCHING_ON);
        showing = false;
    }
}
