// SPDX-License-Identifier: GPL-2.0-only
package org.pdx256.modemswitch;

import android.content.Context;
import android.provider.Settings;
import android.service.quicksettings.Tile;

/**
 * What the app knows about the modem, and how it shows it. Android 16 draws the
 * tile as an icon without a text, so its color and icon have to say it alone:
 * grey is off, and a tap on a grey tile switches on.
 */
enum State {
    OFF(Tile.STATE_INACTIVE, R.drawable.ic_modem_off, R.string.state_off),
    FAILED(Tile.STATE_INACTIVE, R.drawable.ic_modem_fault, R.string.state_failed),
    ON(Tile.STATE_ACTIVE, R.drawable.ic_modem, R.string.state_on),
    CRASHED(Tile.STATE_ACTIVE, R.drawable.ic_modem_fault, R.string.state_crashed),
    STUCK(Tile.STATE_ACTIVE, R.drawable.ic_modem_fault, R.string.state_stuck),
    // Android ignores a tap on a tile that is "unavailable".
    SWITCHING_ON(Tile.STATE_UNAVAILABLE, R.drawable.ic_modem, R.string.state_switching_on),
    SWITCHING_OFF(Tile.STATE_UNAVAILABLE, R.drawable.ic_modem, R.string.state_switching_off),
    UNKNOWN(Tile.STATE_UNAVAILABLE, R.drawable.ic_modem, R.string.state_unknown),
    SILENT(Tile.STATE_UNAVAILABLE, R.drawable.ic_modem, R.string.state_silent),
    OTHER_USER(Tile.STATE_UNAVAILABLE, R.drawable.ic_modem, R.string.state_other_user);

    final int tile;
    final int icon;
    private final int text;

    State(int tile, int icon, int text) {
        this.tile = tile;
        this.icon = icon;
        this.text = text;
    }

    /** The script's line: switch, modem and, while it is on, the number of its last crash. */
    static State of(String line) {
        switch (line.replaceFirst(" [0-9]+$", "")) {
            case "off offline":
                return OFF;
            case "off failed":
                return FAILED;
            case "off running":
            case "off crashed":
                return STUCK;
            case "off busy":
                return SWITCHING_OFF;
            case "on busy":
                return SWITCHING_ON;
            case "on running":
                return ON;
            case "on crashed":
            case "on offline":
                return CRASHED;
            default:
                return UNKNOWN;
        }
    }

    /** A modem that crashes every few seconds is "on" most times one looks, so the text counts. */
    String text(Context context, String line) {
        if (this != ON) return context.getString(text);
        String number = line.replaceFirst(".* ", "");
        int faults = number.matches("[0-9]{1,6}") ? Integer.parseInt(number) : 0;
        if (faults > 0) {
            return context.getResources().getQuantityString(R.plurals.state_on_faults, faults, faults);
        }
        boolean airplane = Settings.Global.getInt(
                context.getContentResolver(), Settings.Global.AIRPLANE_MODE_ON, 0) != 0;
        return context.getString(airplane ? R.string.state_on_airplane : text);
    }
}
