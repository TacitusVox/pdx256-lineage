// SPDX-License-Identifier: Apache-2.0
package com.android.internal.telephony;

import android.app.AlarmManager;
import android.content.Context;
import android.database.ContentObserver;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.Message;
import android.os.PowerManager;
import android.os.SystemClock;
import android.provider.Settings;

/**
 * Per-Phone LOW_DATA_EXPECTED policy for the Xperia 1 VII.
 *
 * <p>The monitors share one looper. Read the mode at each new LOW request
 * and at delivery. Observe changes only while a request is held. The dump
 * reads the live preference and a volatile snapshot without changing state.
 */
final class Pdx256LowDelay {
    private static final String TAG = "Pdx256Low";
    private static final String KEY = "pdx256_low30_enabled";
    private static final String DEFAULT_MODE = "stock";
    private static final String DELAY = "delay";
    private static final String SUPPRESS = "suppress";
    private static final long DELAY_MS = 30_000L;

    static Pdx256LowDelay create(DeviceStateMonitor owner, Phone phone) {
        if (!"lineage_pdx256_r42".equals(Build.PRODUCT)
                || !"pdx256_r42".equals(Build.DEVICE) || !"XQ-FS72".equals(Build.MODEL)) {
            return null;
        }
        return new Pdx256LowDelay(owner, phone);
    }

    private final DeviceStateMonitor mOwner;
    private final Phone mPhone;
    private Pdx256LowDelay mOther;
    private Episode mPending;
    private long mCount;
    private long mFired;
    private long mDropped;
    private long mErrors;
    private long mRestored;
    private volatile String mSummary = "pending=false fired=0 dropped=0 errors=0 restored=0 last=none";

    private Pdx256LowDelay(DeviceStateMonitor owner, Phone phone) {
        mOwner = owner;
        mPhone = phone;
    }

    private String mode() {
        try {
            // The previous two-state control wrote 0 or 1. Only canonical
            // values enable a non-stock mode. Never write settings from here.
            String raw = Settings.Global.getString(mPhone.getContext().getContentResolver(), KEY);
            if ("1".equals(raw)) return DELAY;
            if ("2".equals(raw)) return SUPPRESS;
            return DEFAULT_MODE;
        } catch (RuntimeException unavailable) {
            return DEFAULT_MODE;
        }
    }

    String summary() {
        return "mode=" + mode() + " policy=live-v5 defaultMode=" + DEFAULT_MODE
                + " delayMs=" + DELAY_MS + " " + mSummary;
    }

    private void note(String action, long elapsedMs) {
        mSummary = "pending=" + (mPending != null)
                + " fired=" + mFired + " dropped=" + mDropped + " errors=" + mErrors
                + " restored=" + mRestored + " last=" + action + " n=" + mCount
                + " ms=" + elapsedMs;
    }

    // Resolve the real pair on each admission and callback. A replaced phone,
    // changed topology or different looper must never inherit another hold.
    private Pdx256LowDelay peer() {
        if (Looper.myLooper() != mOwner.getLooper()) return null;
        Phone[] phones = PhoneFactory.getPhones();
        int id = mPhone.getPhoneId();
        if (phones == null || phones.length != 2 || id < 0 || id > 1
                || phones[id] != mPhone || mPhone.getDeviceStateMonitor() != mOwner) {
            return null;
        }
        Phone other = phones[1 - id];
        if (other == null || other.getPhoneId() != 1 - id) return null;
        DeviceStateMonitor partner = other.getDeviceStateMonitor();
        if (partner == null || partner.getLooper() != mOwner.getLooper()) return null;
        Pdx256LowDelay delay = partner.mPdxLowDelay;
        if (delay == null || delay.mPhone != other || delay.mOwner != partner
                || (mOther != null && mOther != delay)
                || (delay.mOther != null && delay.mOther != this)) return null;
        return delay;
    }

    private boolean idle() {
        return mOwner.pdxRadioEligible() && mPhone.isRadioOn()
                && mPhone.getState() == PhoneConstants.State.IDLE
                && !mPhone.isInEmergencyCall() && !mPhone.isInEcm()
                && !mPhone.isInEmergencySmsMode();
    }

    private boolean eligible(Pdx256LowDelay other, boolean delivery) {
        if (other == null || !mOwner.pdxLowRequested() || !idle() || !other.idle()) return false;
        Context c = mPhone.getContext();
        if (Settings.Global.getInt(c.getContentResolver(),
                Settings.Global.AIRPLANE_MODE_ON, -1) != 0) return false;
        // At arm time the peer may still have the screen-off message queued.
        if (!delivery) return true;
        PowerManager power = c.getSystemService(PowerManager.class);
        BatteryManager battery = c.getSystemService(BatteryManager.class);
        return other.mOwner.pdxLowRequested() && mOwner.pdxDisplayStillOff()
                && power != null && !power.isInteractive()
                && battery != null && !battery.isCharging();
    }

    /** Value for the original RIL call. Suppress true only after successfully arming. */
    boolean onTransition(boolean nominal) {
        if (!nominal) {
            interrupt("withdrawn");
            return false;
        }
        if (mPending != null) return false;
        if (DEFAULT_MODE.equals(mode())) return true;
        Episode next = null;
        try {
            Pdx256LowDelay other = peer();
            if (!eligible(other, false)) {
                interrupt("ineligible");
                return true;
            }
            next = new Episode(other);
            next.listen();
            // Read after registration so a mode change during setup is either
            // observed here or reconciled by the registered callback.
            String selected = mode();
            if (DEFAULT_MODE.equals(selected) || !selected.equals(other.mode())) {
                next.clear();
                return true;
            }
            if (DELAY.equals(selected)) next.schedule();
            mOther = other;
            other.mOther = this;
            mPending = next;
            mCount++;
        } catch (RuntimeException unavailable) {
            if (next != null) next.clear();
            mErrors++;
            note("BYPASS-setup", 0);
            return true;
        }
        note(next.alarm == null ? "SUPPRESS" : "SUB", 0);
        return false;
    }

    /** Called on either slot, even if the nominal LOW flag did not change. */
    void interrupt(String reason) {
        Pdx256LowDelay other = mOther;
        drop(reason);
        if (other != null && other.mOther == this) other.drop(reason);
        detachIfIdle();
    }

    private void detachIfIdle() {
        Pdx256LowDelay other = mOther;
        if (mPending == null && other != null && other.mPending == null) {
            if (other.mOther == this) other.mOther = null;
            mOther = null;
        }
    }

    private void drop(String reason) {
        Episode current = mPending;
        if (current == null) return;
        mPending = null;
        current.clear();
        mDropped++;
        note("DROP-" + reason, SystemClock.elapsedRealtime() - current.start);
    }

    private final class Episode {
        AlarmManager alarms;
        AlarmManager.OnAlarmListener alarm;
        final Pdx256LowDelay other;
        final long start = SystemClock.elapsedRealtime();
        final Handler calls = new Handler(mOwner.getLooper()) {
            @Override
            public void handleMessage(Message message) {
                // A precise-call notice invalidates even a call that has just ended.
                if (mPending == Episode.this) interrupt("state");
            }
        };
        final ContentObserver preference = new ContentObserver(mOwner) {
            @Override
            public void onChange(boolean selfChange) {
                reconcile();
            }
        };

        Episode(Pdx256LowDelay other) {
            this.other = other;
        }

        void listen() {
            mPhone.registerForPreciseCallStateChanged(calls, 1, null);
            other.mPhone.registerForPreciseCallStateChanged(calls, 1, null);
            mPhone.getContext().getContentResolver().registerContentObserver(
                    Settings.Global.getUriFor(KEY), false, preference);
        }

        // Each arm owns a distinct callback. An old callback may still be queued
        // after DELAY -> SUPPRESS -> DELAY, even within the same episode.
        void schedule() {
            if (alarm != null) return;
            alarms = mPhone.getContext().getSystemService(AlarmManager.class);
            if (alarms == null) throw new IllegalStateException("Alarm service unavailable");
            alarm = new AlarmManager.OnAlarmListener() {
                @Override
                public void onAlarm() {
                    if (alarm != this) return;
                    alarm = null;
                    reconcile();
                }
            };
            alarms.setExact(AlarmManager.ELAPSED_REALTIME_WAKEUP, start + DELAY_MS,
                    TAG, alarm, mOwner);
        }

        void cancelAlarm() {
            AlarmManager.OnAlarmListener current = alarm;
            alarm = null;
            if (current == null) return;
            try {
                alarms.cancel(current);
            } catch (RuntimeException ignored) { }
        }

        void unlisten() {
            try {
                mPhone.getContext().getContentResolver().unregisterContentObserver(preference);
            } catch (RuntimeException ignored) { }
            try {
                mPhone.unregisterForPreciseCallStateChanged(calls);
            } catch (RuntimeException ignored) { }
            try {
                other.mPhone.unregisterForPreciseCallStateChanged(calls);
            } catch (RuntimeException ignored) { }
        }

        void clear() {
            unlisten();
            cancelAlarm();
        }

        // On an eligible hold, Stock restores the hint immediately. Suppress
        // keeps watching without a wake alarm. Delay always uses the original
        // LOW edge, including when returning from Suppress.
        private void reconcile() {
            if (mPending != this) return;
            String selected;
            long elapsed;
            try {
                if (peer() != other || !eligible(other, true)) {
                    interrupt("state");
                    return;
                }
                selected = mode();
                if (!selected.equals(other.mode())) {
                    interrupt("mode");
                    return;
                }
                elapsed = SystemClock.elapsedRealtime() - start;
                if (SUPPRESS.equals(selected)) {
                    cancelAlarm();
                    note("SUPPRESS", elapsed);
                    return;
                }
                if (DELAY.equals(selected) && elapsed < DELAY_MS) {
                    schedule();
                    note("SUB", elapsed);
                    return;
                }
            } catch (RuntimeException unavailable) {
                mErrors++;
                interrupt("recheck");
                return;
            }
            if (mPending != this) return;
            boolean delay = DELAY.equals(selected);
            mPending = null;
            detachIfIdle();
            clear();
            try {
                mOwner.pdxSendDelayedLow();
            } catch (RuntimeException failed) {
                // A failed attempt must not retry a command after a modem transition.
                mErrors++;
                mDropped++;
                note("DROP-send", SystemClock.elapsedRealtime() - start);
                return;
            }
            if (delay) mFired++;
            else mRestored++;
            note(delay ? "FIRE" : "RESTORE", SystemClock.elapsedRealtime() - start);
        }
    }
}
