// SPDX-License-Identifier: GPL-2.0-only
package org.pdx256.camerabutton;

import android.Manifest;
import android.app.ActivityManager;
import android.content.BroadcastReceiver;
import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraManager;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.os.SystemProperties;
import android.os.UserHandle;
import android.os.VibrationAttributes;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.provider.Settings;
import android.util.Log;
import android.view.KeyEvent;
import android.view.ViewConfiguration;
import android.view.WindowManager;

import com.android.internal.os.DeviceKeyHandler;
import com.android.internal.util.ScreenshotHelper;

import lineageos.providers.LineageSettings;

import java.util.Arrays;
import java.util.Collections;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Holding the camera button opens the camera while the button is still down; a quick press takes a
 * screenshot. Both buzz. LineageOS itself opens the camera when a held button is let go, without a
 * buzz, and has no screenshot on it.
 *
 * <p>LineageOS loads this class into Android's core process, so nothing may escape from it, not
 * even an Error: the process would go down and take all of Android with it. LineageOS asks a
 * handler about every key twice: before the key is queued and, if the handler lets it pass, again
 * before an app gets it.
 */
public final class KeyHandler implements DeviceKeyHandler {
    private static final String TAG = "CameraButton";
    /** With 1 in it, all of this stays out from the next start on. Setting it needs root. */
    private static final String OFF = "persist.pdx256.camera_button.off";
    /** The last two starts of the core process, in milliseconds since the phone started. */
    private static final String LAST_START = "sys.pdx256.camera_button.last_start";
    private static final String START_BEFORE = "sys.pdx256.camera_button.start_before";
    private static final int TEN_MINUTES = 10 * 60 * 1000;
    /** LineageOS's system bar opens the camera for this one, on a dark or locked screen too. */
    private static final String OPEN_CAMERA = "lineageos.intent.action.SCREEN_CAMERA_GESTURE";
    /** Long enough for the long press and for the screen to come on. */
    private static final int AWAKE_MS = 3000;
    /** Long enough for the camera app to start and to take a camera. */
    private static final int OPENING_MS = 2000;
    /** Long enough for an app to change the lens: it closes one camera and opens another. */
    private static final int CHANGING_MS = 1000;

    private final Context mContext;
    /** If not, every key is left to LineageOS and nothing below is used. */
    private final boolean mOn;
    private PowerManager mPower;
    private CameraManager mCameras;
    private PowerManager.WakeLock mAwake;
    private final Handler mHandler = new Handler(Looper.getMainLooper());
    private final Set<String> mUnavailable = ConcurrentHashMap.newKeySet();
    private final Runnable mHeld = this::held;

    /** The last press, known by the time it began, and what may come of it. */
    private long mPress = -1;
    private boolean mMayOpen;
    private boolean mMayShoot;

    /** The last half press, known the same way, and whether the phone was dark when it began. */
    private long mHalfPress = -1;
    private boolean mFromDark;

    /** Until then an app may be about to take a camera. */
    private volatile long mExpected;

    public KeyHandler(Context context) {
        mContext = context;
        mOn = !SystemProperties.getBoolean(OFF, false) && !isThirdStartInTenMinutes();
        if (!mOn) {
            Log.w(TAG, "The button is left to LineageOS: switched off, or Android keeps restarting");
            return;
        }
        mPower = context.getSystemService(PowerManager.class);
        mCameras = context.getSystemService(CameraManager.class);
        mAwake = mPower.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "pdx256:CameraButton");
        mAwake.setReferenceCounted(false);
        mCameras.registerAvailabilityCallback(new CameraManager.AvailabilityCallback() {
            @Override
            public void onCameraAvailable(String id) {
                mUnavailable.remove(id);
                expectCamera(CHANGING_MS);
            }

            @Override
            public void onCameraUnavailable(String id) {
                mUnavailable.add(id);
            }
        }, mHandler);
        context.registerReceiverAsUser(new BroadcastReceiver() {
            @Override
            public void onReceive(Context system, Intent unlocked) {
                launchByDefault(unlocked.getIntExtra(Intent.EXTRA_USER_HANDLE, UserHandle.USER_NULL));
            }
        }, UserHandle.ALL, new IntentFilter(Intent.ACTION_USER_UNLOCKED), null, mHandler);
        Log.i(TAG, "ready");
    }

    /**
     * After five starts of its core process within ten minutes Android goes into its rescue mode,
     * which ends in an offer to erase the phone. If this class is what brings the process down,
     * the third start goes without it and Android stays up. If not, that start loses nothing but
     * this button's extras.
     */
    private static boolean isThirdStartInTenMinutes() {
        long now = SystemClock.uptimeMillis();
        long last = SystemProperties.getLong(LAST_START, -TEN_MINUTES);
        long before = SystemProperties.getLong(START_BEFORE, -TEN_MINUTES);
        SystemProperties.set(START_BEFORE, Long.toString(last));
        SystemProperties.set(LAST_START, Long.toString(now));
        return now - before < TEN_MINUTES;
    }

    /**
     * LineageOS's own switch for the held button is off until someone turns it on. On a phone
     * with a camera button it starts out on. One that was ever used stays as it is.
     */
    private void launchByDefault(int user) {
        try {
            ContentResolver resolver = mContext.getContentResolver();
            String name = LineageSettings.System.CAMERA_LAUNCH;
            if (user != UserHandle.USER_NULL
                    && LineageSettings.System.getStringForUser(resolver, name, user) == null) {
                LineageSettings.System.putIntForUser(resolver, name, 1, user);
            }
        } catch (Throwable e) {
            Log.w(TAG, "The switch stays as it is", e);
        }
    }

    /** Returns null for a key that is taken, and the key itself for one that is not. */
    @Override
    public KeyEvent handleKeyEvent(KeyEvent event) {
        if (!mOn) return event;
        int key = event.getKeyCode();
        try {
            if (key == KeyEvent.KEYCODE_FOCUS) noteHalfPress(event);
            return key == KeyEvent.KEYCODE_CAMERA && isOurs(event) ? null : event;
        } catch (Throwable e) {
            Log.w(TAG, "This press is left to LineageOS", e);
            return event;
        }
    }

    /**
     * On its way down the button is half pressed first. With "Wake device" on, LineageOS lights
     * the phone for that, right after it has asked here. The full press then finds it lit.
     */
    private synchronized void noteHalfPress(KeyEvent event) {
        if (event.getDownTime() <= mHalfPress) return;
        mHalfPress = event.getDownTime();
        mFromDark = !mPower.isInteractive();
    }

    /**
     * A press is taken as a whole or not at all. A press that is taken only once the camera
     * opens would go on in the camera app, which could take a picture on release.
     */
    private synchronized boolean isOurs(KeyEvent event) throws CameraAccessException {
        if (event.getDownTime() != mPress) {
            if (event.getAction() != KeyEvent.ACTION_DOWN || event.getRepeatCount() > 0) return false;
            mPress = event.getDownTime();
            mMayOpen = mMayShoot = false;
            decide();
            mHandler.removeCallbacks(mHeld);
            if (mMayOpen || mMayShoot) {
                mAwake.acquire(AWAKE_MS);
                mHandler.postDelayed(mHeld, ViewConfiguration.getLongPressTimeout());
            }
        } else if (event.getAction() == KeyEvent.ACTION_UP && mHandler.hasCallbacks(mHeld)
                && event.getEventTime() - event.getDownTime() < ViewConfiguration.getLongPressTimeout()) {
            // The key's own times decide: while Android is busy, a long hold is still waiting here too.
            mHandler.removeCallbacks(mHeld);
            mAwake.release();
            if (mMayShoot && !event.isCanceled()) mHandler.post(this::shoot);
        }
        return mMayOpen || mMayShoot;
    }

    /**
     * An app that uses a camera gets the button as its shutter, also while the camera app is still
     * starting or an app changes the lens. Two of LineageOS's options need the whole press for
     * themselves: "Wake device" never sees a press that is taken here, and "Screen peek" sends the
     * phone to sleep on release unless it has seen the press. Without the first, LineageOS ignores
     * the second.
     */
    private void decide() throws CameraAccessException {
        if (SystemClock.uptimeMillis() < mExpected || isCameraInUse()
                || Settings.Secure.getIntForUser(mContext.getContentResolver(),
                        Settings.Secure.USER_SETUP_COMPLETE, 0, UserHandle.USER_CURRENT) != 1) {
            return;
        }
        boolean lit = mPower.isInteractive();
        if (isSet(LineageSettings.System.CAMERA_WAKE_SCREEN)
                && (!lit || isSet(LineageSettings.System.CAMERA_SLEEP_ON_RELEASE))) {
            return;
        }
        boolean open = isSet(LineageSettings.System.CAMERA_LAUNCH);
        boolean shoot = lit && !mFromDark && QuickPress.isOn(mContext.createContextAsUser(
                UserHandle.of(ActivityManager.getCurrentUser()), 0));
        mMayOpen = open;
        mMayShoot = shoot;
    }

    private void expectCamera(int milliseconds) {
        mExpected = Math.max(mExpected, SystemClock.uptimeMillis() + milliseconds);
    }

    /** Android also calls a camera unavailable that was unplugged, and never takes it back. */
    private boolean isCameraInUse() throws CameraAccessException {
        return !mUnavailable.isEmpty()
                && !Collections.disjoint(mUnavailable, Arrays.asList(mCameras.getCameraIdList()));
    }

    private boolean isSet(String name) {
        ContentResolver resolver = mContext.getContentResolver();
        return LineageSettings.System.getIntForUser(resolver, name, 0, UserHandle.USER_CURRENT) == 1;
    }

    private void held() {
        synchronized (this) {
            if (!mMayOpen) return;
        }
        Log.i(TAG, "held, opening the camera");
        // At once, so that the finger knows it can let go. In LineageOS 23.2 the system bar adds a
        // second, longer buzz as it opens the camera. That one is not ours to count on: LineageOS
        // means to leave the buzz to whoever sends this broadcast.
        buzz(VibrationEffect.EFFECT_HEAVY_CLICK);
        try {
            mContext.sendBroadcastAsUser(new Intent(OPEN_CAMERA), UserHandle.CURRENT,
                    Manifest.permission.STATUS_BAR_SERVICE);
            expectCamera(OPENING_MS);
        } catch (Throwable e) {
            Log.w(TAG, "The camera could not be opened", e);
        }
    }

    /** The way Android itself takes a screenshot for a key. */
    private void shoot() {
        Log.i(TAG, "quick press, taking a screenshot");
        buzz(VibrationEffect.EFFECT_CLICK);
        try {
            new ScreenshotHelper(mContext).takeScreenshot(
                    WindowManager.ScreenshotSource.SCREENSHOT_KEY_OTHER, mHandler, null);
        } catch (Throwable e) {
            Log.w(TAG, "No screenshot", e);
        }
    }

    private void buzz(int effect) {
        try {
            mContext.getSystemService(Vibrator.class).vibrate(
                    VibrationEffect.createPredefined(effect),
                    VibrationAttributes.createForUsage(VibrationAttributes.USAGE_HARDWARE_FEEDBACK));
        } catch (Throwable e) {
            Log.w(TAG, "No buzz", e);
        }
    }
}
