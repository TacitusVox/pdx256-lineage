// SPDX-License-Identifier: Apache-2.0
package com.android.internal.telephony;

import android.provider.Settings;
import android.content.Context;
import com.android.settings.network.Pdx256Low30PreferenceController;
import com.android.settings.R;
import androidx.preference.ListPreference;
import java.util.List;
import java.util.Objects;

/** Simulated contexts share one Global store across Settings and both phone IDs. */
public final class Integration {
    static int checks;

    static void want(boolean predicate, String caseName) {
        checks++;
        if (!predicate) throw new AssertionError(caseName);
    }

    static final String KEY = "pdx256_low30_enabled";
    static final String[] TAGS = {"stock", "delay", "suppress"};
    static final int[] SUMMARIES = {R.string.pdx256_low30_stock_summary,
        R.string.pdx256_low30_delay_summary, R.string.pdx256_low30_suppress_summary};

    final Exercise phone;
    final Context ui;
    final Pdx256Low30PreferenceController ctl;
    final ListPreference widget = new ListPreference();

    Integration(String choice) {
        phone = new Exercise(choice, false);
        // Simulate two contexts consulting one settings store.
        ui = new Context(phone.c.resolver);
        ctl = new Pdx256Low30PreferenceController(ui);
    }

    void mode(int wanted) {
        want(("" + wanted).equals(widget.value), "selection wrong");
        want(widget.summary == SUMMARIES[wanted], "summary wrong");
        for (Phone p : List.of(phone.a, phone.b)) {
            want(p.monitor.mPdxLowDelay.summary().contains("mode=" + TAGS[wanted] + " "),
                    "radio mode " + p.getPhoneId());
        }
    }

    void open(int wanted) {
        int writes = Settings.Global.writes;
        ctl.updateState(widget);
        mode(wanted);
        want(writes == Settings.Global.writes, "render wrote a setting");
    }

    void choose(int n) {
        want(ctl.onPreferenceChange(widget, "" + n), "change rejected");
        want(("" + n).equals(ui.resolver.raw.get(KEY)), "store mismatch");
        mode(n);
        open(n);
    }

    void screenOff(int n) {
        phone.screen(false);
        phone.nominal(true);
        phone.low(n == 0);
        want(phone.c.timers.jobs.size() == (n == 1 ? 2 : 0), "alarm count");
        want(phone.c.resolver.observerCount() == (n == 0 ? 0 : 2), "observers");
    }

    static void firstRead() {
        for (String raw : new String[]{null, "0", "1", "2", "3", "01", "+1", " 2", "true", ""}) {
            Integration s = new Integration(raw);
            int m = "1".equals(raw) ? 1 : "2".equals(raw) ? 2 : 0;
            s.open(m);
            want(Objects.equals(raw, s.ui.resolver.raw.get(KEY)), "existing value changed");
            s.screenOff(m);
            s.phone.time(29999);
            s.phone.low(m == 0);
            s.phone.time(1);
            if (m == 1) s.phone.low(false, true);
            else s.phone.low(m == 0);
            s.phone.time(86_400_000L);
            if (m == 2) s.phone.low(false);
            s.phone.screen(true);
            s.phone.clean();
        }
    }

    static void transitions() {
        for (int before = 0; before < 3; before++) {
            for (int after = 0; after < 3; after++) {
                for (long t : new long[]{0, 1, 20000, 29999, 30000, 35000, 86_400_000L}) {
                    transition(before, after, t);
                }
            }
        }
    }

    static void transition(int before, int after, long t) {
        Integration s = new Integration(null);
        s.open(0);
        s.choose(before);
        s.screenOff(before);
        s.phone.time(t);
        s.choose(after);
        // A delivered hint cannot be withdrawn by changing the preference.
        // A held hint follows the current mode, measured from the original edge.
        boolean sent = (before == 0) || (before == 1 && t >= 30000)
                || after == 0 || (after == 1 && t >= 30000);
        if (before == 0) s.phone.low(true);
        else if (sent) s.phone.low(false, true);
        else s.phone.low(false);
        want(s.phone.c.timers.jobs.size() == (!sent && after == 1 ? 2 : 0), "mid-switch alarm");
        if (!sent && after == 1) {
            s.phone.time(29999 - t);
            s.phone.low(false);
            s.phone.time(1);
        }
        s.phone.time(86_400_000L);
        if (before == 0) s.phone.low(true);
        else if (sent || after == 1) s.phone.low(false, true);
        else s.phone.low(false);
        s.phone.screen(true);
        s.phone.clean();
        s.phone.a.mCi.low.clear();
        s.phone.b.mCi.low.clear();
        s.screenOff(after);
        s.phone.screen(true);
        s.phone.clean();
    }

    static void rejected() {
        Integration s = new Integration("1");
        s.open(1);
        s.screenOff(1);
        int writes = Settings.Global.writes;
        for (Object x : new Object[]{-1, 1, 2, "01", null, "+1", " 2", "-1", "3"}) {
            want(!s.ctl.onPreferenceChange(s.widget, x), "invalid accepted");
        }
        s.ui.users.blocked = true;
        want(!s.ctl.onPreferenceChange(s.widget, "2"), "policy ignored");
        want(Settings.Global.writes == writes, "invalid settings write");
        s.ui.users.blocked = false;
        s.open(1);
        s.phone.time(30000);
        s.phone.low(false, true);
        s.phone.clean();
    }

    static void pending() {
        Integration s = new Integration("1");
        s.open(1);
        s.screenOff(1);
        var stale = List.copyOf(s.phone.c.timers.jobs);
        s.phone.time(8000);
        s.choose(2);
        want(s.phone.c.timers.jobs.isEmpty(), "delayed task left");
        s.phone.time(20000);
        s.choose(1);
        stale.forEach(t -> t.dispatch());
        s.phone.low(false);
        s.phone.time(1999);
        s.phone.low(false);
        s.phone.time(1);
        s.phone.low(false, true);
        s.phone.clean();
        Integration e = new Integration("2");
        e.open(2);
        e.screenOff(2);
        e.phone.b.call(PhoneConstants.State.OFFHOOK);
        e.choose(0);
        e.phone.time(40000);
        e.phone.low(false);
        e.phone.clean();
    }

    public static void main(String[] args) {
        firstRead();
        transitions();
        rejected();
        pending();
        System.out.println("PASS | Settings and both phone monitors | 63 mode and timing cases"
                + " | " + checks + " UI and state checks | " + Exercise.checks + " phone checks");
    }
}
