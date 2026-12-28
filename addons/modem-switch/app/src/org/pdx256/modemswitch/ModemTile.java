// SPDX-License-Identifier: GPL-2.0-only
package org.pdx256.modemswitch;

import android.graphics.drawable.Icon;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

/** The quick settings tile. A long press opens the page that explains it. */
public class ModemTile extends TileService {
    private Watch watch;

    @Override
    public void onCreate() {
        super.onCreate();
        Link.prepare(this);
        watch = new Watch(this, this::show);
    }

    @Override
    public void onStartListening() {
        watch.start();
    }

    @Override
    public void onStopListening() {
        watch.stop();
    }

    /** Only switches on, and also on the lock screen: somebody may need an emergency call. */
    @Override
    public void onClick() {
        Link.ask(this, true);
    }

    private void show(State state, String text) {
        Tile tile = getQsTile();
        if (tile == null) return;
        tile.setState(state.tile);
        tile.setIcon(Icon.createWithResource(this, state.icon));
        tile.setSubtitle(text);
        tile.setStateDescription(text);
        // Switching off ends emergency calls. So a tap then opens the page, which
        // says so and which Android shows only after the phone is unlocked.
        tile.setActivityLaunchForClick(
                state.tile == Tile.STATE_ACTIVE ? ModemActivity.open(this) : null);
        tile.updateTile();
    }
}
