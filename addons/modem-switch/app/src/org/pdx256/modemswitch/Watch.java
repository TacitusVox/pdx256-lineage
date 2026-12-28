// SPDX-License-Identifier: GPL-2.0-only
package org.pdx256.modemswitch;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.os.FileObserver;
import android.os.Handler;
import android.os.Looper;
import android.os.UserManager;

/** Keeps the tile or the page up to date for as long as somebody can see it. */
final class Watch {
    interface View {
        void show(State state, String text);
    }

    /** The script answers at once, or after it has looked at a stopped modem for a while. */
    private static final long ANSWER = 15_000;
    /** The longest it can take to switch, with everything it tries. */
    private static final long SWITCHING = 180_000;

    private final Context context;
    private final View view;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable giveUp = this::giveUp;
    private final BroadcastReceiver airplane = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            show();
        }
    };
    private FileObserver observer;
    private boolean silent;
    private State seen;

    Watch(Context context, View view) {
        this.context = context;
        this.view = view;
    }

    void start() {
        // The script reads the files of the phone's first user only.
        if (!context.getSystemService(UserManager.class).isSystemUser()) {
            view.show(State.OTHER_USER, State.OTHER_USER.text(context, ""));
            return;
        }
        Link.prepare(context);
        observer = Link.observe(context, main, this::answered);
        observer.startWatching();
        context.registerReceiver(airplane,
                new IntentFilter(Intent.ACTION_AIRPLANE_MODE_CHANGED), Context.RECEIVER_NOT_EXPORTED);
        silent = false;
        show();
        waitForAnswer();
        Link.look(context);
    }

    void stop() {
        if (observer == null) return;
        observer.stopWatching();
        observer = null;
        context.unregisterReceiver(airplane);
        main.removeCallbacksAndMessages(null);
    }

    void ask(boolean on) {
        Link.ask(context, on);
        waitForAnswer();
        // Back to what is true, should nobody listen.
        main.postDelayed(this::show, 3000);
    }

    private void answered() {
        silent = false;
        main.removeCallbacks(giveUp);
        show();
        if (switching()) waitForAnswer();
    }

    private void waitForAnswer() {
        main.removeCallbacks(giveUp);
        main.postDelayed(giveUp, switching() ? SWITCHING : ANSWER);
    }

    private void giveUp() {
        silent = true;
        show();
    }

    private boolean switching() {
        return seen == State.SWITCHING_ON || seen == State.SWITCHING_OFF;
    }

    private void show() {
        String line = Link.read(context);
        seen = silent ? State.SILENT : State.of(line);
        view.show(seen, seen.text(context, line));
    }
}
