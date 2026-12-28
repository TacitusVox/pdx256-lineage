// SPDX-License-Identifier: GPL-2.0-only
package org.pdx256.modemswitch;

import android.content.Context;
import android.os.FileObserver;
import android.os.Handler;
import android.util.Log;

import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;

/**
 * The three small files through which this app and the add-on's root script talk.
 * The app has no root: it writes "on" or "off" to "want", and anything to "look"
 * to be told the news. The script answers in "state".
 */
final class Link {
    private static final String TAG = "ModemSwitch";
    private static final String WANT = "want";
    private static final String LOOK = "look";
    private static final String STATE = "state";

    private Link() {}

    /** Readable before the first unlock, so the tile works on the lock screen. */
    private static File file(Context context, String name) {
        return new File(context.createDeviceProtectedStorageContext().getFilesDir(), name);
    }

    /** The script waits for the last of these files, so they are made as soon as the app runs. */
    static void prepare(Context context) {
        for (String name : new String[] {STATE, WANT, LOOK}) {
            try {
                file(context, name).createNewFile();
            } catch (IOException e) {
                Log.w(TAG, "cannot make " + name, e);
            }
        }
    }

    static String read(Context context) {
        try {
            return new String(Files.readAllBytes(file(context, STATE).toPath()),
                    StandardCharsets.UTF_8).trim();
        } catch (IOException e) {
            Log.w(TAG, "cannot read the state", e);
            return "";
        }
    }

    static void ask(Context context, boolean on) {
        write(context, WANT, on ? "on\n" : "off\n");
    }

    static void look(Context context) {
        write(context, LOOK, "look\n");
    }

    /** Written in place: the script watches these very files. */
    private static void write(Context context, String name, String word) {
        try {
            Files.write(file(context, name).toPath(), word.getBytes(StandardCharsets.UTF_8));
        } catch (IOException e) {
            Log.w(TAG, "cannot write " + name, e);
        }
    }

    /** Calls back on that thread each time the script has written a state. */
    static FileObserver observe(Context context, Handler thread, Runnable changed) {
        return new FileObserver(file(context, STATE), FileObserver.CLOSE_WRITE) {
            @Override
            public void onEvent(int event, String path) {
                thread.post(changed);
            }
        };
    }
}
