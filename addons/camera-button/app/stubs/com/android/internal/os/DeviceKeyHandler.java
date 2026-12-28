package com.android.internal.os;

import android.view.KeyEvent;

/** Stand-in for LineageOS's own, to compile against. It is not packed. */
public interface DeviceKeyHandler {
    KeyEvent handleKeyEvent(KeyEvent event);
}
