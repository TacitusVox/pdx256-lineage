// SPDX-License-Identifier: Apache-2.0
package com.android.internal.telephony;

import static com.android.internal.telephony.DeviceStateMonitor.*;
import android.content.Context;
import android.os.Build;
import android.os.SystemClock;
import java.util.List;
import java.io.StringWriter;
import java.io.PrintWriter;
import com.android.internal.telephony.flags.FeatureFlags;

public final class Exercise {
    static int checks;
    static final String KEY = "pdx256_low30_enabled";
    static final String OLD_KEY = "pdx256_low30_boot";
    static void expect(boolean ok, String tag) {
        ++checks;
        if (!ok) throw new AssertionError(tag);
    }

    final Context c = new Context();
    final Phone a = new Phone(0, c);
    final Phone b = new Phone(1, c);
    Exercise() { this("1", false); }

    Exercise(String choice, boolean legacy) {
        c.resolver.setRaw(KEY,choice);
        c.resolver.set("airplane_mode_on", 0);
        PhoneFactory.phones = new Phone[]{a,b};
        if (legacy) {
            c.resolver.set(OLD_KEY, 1);
            c.resolver.set("pdx256_low_delay", 1);
        }
        for (Phone p : List.of(a,b)) p.monitor = new DeviceStateMonitor(p, new FeatureFlags(){});
    }
    void screen(boolean on) {
        c.power.interactive = on;
        c.display.change(on);
    }
    void event(int what, boolean state) {
        for (Phone p : List.of(a,b)) p.monitor.obtainMessage(what, state ? 1 : 0, 0).sendToTarget();
    }
    void time(long delta) {
        SystemClock.now += delta;
        c.timers.drain();
    }
    void low(Boolean... values) {
        for (Phone p : List.of(a,b)) {
            expect(p.mCi.low.equals(List.of(values)), "slot "+p.getPhoneId()+" expected "+List.of(values)+" got "+p.mCi.low);
        }
    }
    String dump() {
        StringWriter out = new StringWriter();
        a.monitor.dump(null,new PrintWriter(out),new String[0]);
        return out.toString();
    }
    void nominal(boolean value) {
        expect(dump().contains("mIsLowDataExpected="+value), "nominal LOW "+value);
    }
    void clean() {
        expect(a.listenerCount()==0 && b.listenerCount()==0, "call listeners released");
        expect(c.timers.jobs.isEmpty(), "no alarm left");
        expect(c.resolver.observerCount()==0, "switch observers released");
    }

    static void stock(Exercise e) {
        expect(!e.dump().contains("PDX_LOW30") || e.dump().contains("PDX_LOW30 slot=0 mode=stock"),
                "no active policy");
        e.screen(false);
        e.low(true);
        e.nominal(true);
        expect(e.a.mCi.filters.equals(List.of(32)), "stock OFF filter");
        e.clean();
        e.time(31000);
        e.low(true);
        e.screen(true);
        e.low(true,false);
        e.nominal(false);
        expect(e.a.mCi.filters.equals(List.of(32,127)), "stock ON filter");
        expect(e.c.timers.jobs.isEmpty(),"stock alarm");
        e.clean();
    }
    void held() {
        low(false);
        nominal(true);
        expect(dump().contains("delayMs=30000 pending=true"),"pending dump");
        expect(a.listenerCount()>0 && b.listenerCount()>0,"call guards active");
        expect(c.resolver.observerCount()==2, "two switch guards active");
        expect(c.timers.jobs.size()==2, "two pending alarms");
        for (var t:c.timers.jobs) {
            expect(t.due()==SystemClock.now+30000L, "30s from LOW edge");
        }
    }

    static void settingGate() {
        // Defaults, malformed values and stale preferences must retain stock behavior.
        Exercise off = new Exercise(null, false);
        expect(off.dump().contains("PDX_LOW30 slot=0 mode=stock policy=live-v5"), "off dump");
        expect(off.dump().contains("defaultMode=stock"), "clean build default");
        stock(off);
        expect(!off.c.resolver.raw.containsKey(KEY), "no switch seeded");
        stock(new Exercise(null, true));
        for (String choice : List.of("0", "", "yes", "true", "3", "-1", "+2", "02", " 2", "2 ", "2\n", "01", "+1", " 1", "1 ", "1\n")) {
            stock(new Exercise(choice, true));
        }
        Exercise unavailable = new Exercise();
        unavailable.c.resolver.failSwitchRead=true;
        stock(unavailable);
        // An unreadable switch on one ID cannot enable a delay on its peer.
        for (int failedId : new int[]{0,1}) {
            Exercise e = new Exercise("1", true);
            Context denied = new Context();
            denied.display.display.lit=false;
            denied.power.interactive=false;
            denied.resolver.set("airplane_mode_on",0);
            denied.resolver.failSwitchRead=true;
            PhoneFactory.phones[failedId].context=denied;
            e.screen(false);
            e.low(true);
            e.clean();
            e.time(31000);
            e.low(true);
        }
        // Legacy global settings cannot opt out either.
        Exercise e = new Exercise();
        e.c.resolver.set(OLD_KEY,0);
        e.c.resolver.set("pdx256_low_delay",0);
        e.screen(false);
        e.held();
        e.screen(true);
        e.clean();
        expect(e.c.resolver.switchReads>0, "live switch read");
        stock(new Exercise("0",true));  // Restart after switching back off.
    }

    static void firstBoot() {
        // Opt-in already present at process start. No unlock or boot receiver needed.
        for (int boot = 0; boot < 2; boot++) {
            Exercise e = new Exercise();
            expect(!e.c.resolver.values.containsKey(OLD_KEY), "absent override");
            expect(e.dump().contains("policy=live-v5"), "native build identified");
            expect(e.dump().contains("PDX_LOW30 slot=0 mode=delay "), "on dump");
            e.screen(false);
            e.held();
            e.time(8000);
            e.screen(true);
            e.low(false,false);
            e.clean();
            e.screen(false);
            e.time(29999);
            e.low(false,false,false);
            e.time(1);
            e.low(false,false,false,true);
            e.clean();
            expect(!e.c.resolver.values.containsKey(OLD_KEY),"no settings writes");
        }
        Exercise e;
        for (String mode:List.of("unknown-airplane","settings-failure","malformed","missing-peer","call")) {
            e=new Exercise();
            switch(mode) {
                case "unknown-airplane" -> e.c.resolver.values.remove("airplane_mode_on");
                case "settings-failure" -> e.c.resolver.badRead=true;
                case "malformed" -> e.c.resolver.malformed=true;
                case "missing-peer" -> PhoneFactory.phones=null;
                case "call" -> e.b.state=PhoneConstants.State.RINGING;
            }
            e.screen(false);
            e.low(true);
            e.clean();
        }
    }

    static void liveSwitch() {
        // A change to ON does not invent a new LOW edge, including on an
        // already dark display. The same monitor instances pick up the next edge.
        Exercise e = new Exercise(null, false);
        e.screen(false);
        e.low(true);
        e.c.resolver.set(KEY,1);
        expect(e.dump().contains("mode=delay"), "live enabled summary");
        e.time(31000);
        e.clean();
        e.low(true);
        e.screen(true);
        e.screen(false);
        e.low(true,false,false);
        var stale = List.copyOf(e.c.timers.jobs);
        var oldNotice = e.c.resolver.queuedChange(KEY);
        e.time(9000);
        e.c.resolver.set(KEY,1);
        expect(e.c.timers.jobs.equals(stale), "redundant ON preserves deadline");
        e.c.resolver.set(KEY,0);
        e.low(true,false,false,true);
        e.nominal(true);
        e.clean();
        expect(e.dump().contains("mode=stock"), "live disabled summary");
        expect(e.dump().contains("restored=1 last=RESTORE"), "restore distinguished from fire");
        e.c.resolver.set(KEY,0);
        e.c.resolver.set(KEY,1);
        e.low(true,false,false,true);
        e.clean();
        e.screen(true);
        e.screen(false);
        e.time(21000);
        // A queued old notice must not observe OFF on behalf of the new hold.
        e.c.resolver.raw.put(KEY,"0");
        stale.forEach(t->t.dispatch());
        oldNotice.run();
        e.low(true,false,false,true,false,false);
        expect(e.c.timers.jobs.size()==2, "old notifications ignored");
        e.c.resolver.set(KEY,1);
        e.time(8999);
        e.low(true,false,false,true,false,false);
        e.time(1);
        e.low(true,false,false,true,false,false,true);
        e.clean();
        e.c.resolver.set(KEY,0);
        e.screen(true);
        e.screen(false);
        e.low(true,false,false,true,false,false,true,false,true);
        e.clean();

        // Deletion, malformed input or a switch read failure all mean OFF.
        for (String value : new String[]{null, "01", "bad", "unavailable"}) {
            e = new Exercise();
            e.screen(false);
            e.held();
            e.time(5000);
            if ("unavailable".equals(value)) e.c.resolver.failSwitchRead=true;
            e.c.resolver.setRaw(KEY,value);
            e.low(false,true);
            e.clean();
            e.time(40000);
            e.low(false,true);
        }

        // Simulate notification lag, including an early alarm after switching off.
        for (long elapsed : new long[]{12500,30000,45000}) {
            e = new Exercise();
            e.screen(false);
            e.held();
            Runnable notice = e.c.resolver.queuedChange(KEY);
            e.c.resolver.raw.put(KEY,"0");
            int reads = e.c.resolver.switchReads;
            e.time(elapsed);
            if (elapsed<30000) {
                for (var job : List.copyOf(e.c.timers.jobs)) {
                    e.c.timers.jobs.remove(job);
                    job.dispatch();
                }
            }
            expect(e.c.resolver.switchReads>reads,"alarm re-reads live switch");
            expect(e.dump().contains("restored=1 last=RESTORE"),"OFF wins on alarm");
            e.low(false,true);
            e.clean();
            notice.run();
            e.low(false,true);
        }

        // Race between checking the preference and registering. The original
        // request must go through, with all partial registrations unwound.
        e = new Exercise();
        var resolver = e.c.resolver;
        resolver.onRegister = ()->resolver.raw.put(KEY,"0");
        e.screen(false);
        e.low(true);
        e.clean();
        e = new Exercise();
        e.c.resolver.failObserve=true;
        e.screen(false);
        e.low(true);
        e.clean();

        // No retry if the RIL rejects restoration. Other slots are independent.
        e = new Exercise();
        e.screen(false);
        e.held();
        e.a.mCi.failSend=true;
        e.c.resolver.set(KEY,0);
        e.a.mCi.failSend=false;
        e.time(31000);
        e.clean();
        expect(e.a.mCi.low.equals(List.of(false)), "no retry after restoration failure");
        expect(e.b.mCi.low.equals(List.of(false,true)), "peer independently restored");
        expect(e.dump().contains("dropped=1 errors=1"), "failed restoration counted");
    }

    static void guardedDelivery() {
        // Exercise every delivery path and both directions of mode changes.
        for (String change : List.of("alarm","10","20","21","12")) {
            for (String guard : List.of("display","interactive","charging","projection",
                    "emergency","peer-emergency","sms","ecm","ringing","in-call","radio",
                    "airplane","airplane-read","no-phones","reordered","new-phone",
                    "missing-monitor","new-monitor","single-slot","projection-event")) {
                Exercise e = new Exercise(change.startsWith("2") ? "2" : "1", false);
                e.screen(false);
                if (change.startsWith("2")) e.suppressed(); else e.held();
                var stale = List.copyOf(e.c.timers.jobs);
                Runnable notice = e.c.resolver.queuedChange(KEY);
                e.time(10000);
                switch(guard) {
                    case "display" -> e.c.display.display.lit=true;
                    case "interactive" -> e.c.power.interactive=true;
                    case "charging" -> e.c.battery.charging=true;
                    case "projection" ->
                        e.c.getSystemService(android.app.UiModeManager.class).projection=1;
                    case "emergency" -> e.a.emergency=true;
                    case "peer-emergency" -> e.b.emergency=true;
                    case "sms" -> e.b.emergencySms=true;
                    case "ecm" -> e.a.ecm=true;
                    case "ringing" -> e.b.state=PhoneConstants.State.RINGING;
                    case "in-call" -> e.a.state=PhoneConstants.State.OFFHOOK;
                    case "radio" -> e.b.radio=false;
                    case "airplane" -> e.c.resolver.set("airplane_mode_on",1);
                    case "airplane-read" -> e.c.resolver.badRead=true;
                    case "no-phones" -> PhoneFactory.phones=null;
                    case "reordered" -> PhoneFactory.phones=new Phone[]{e.b,e.a};
                    case "new-phone" -> PhoneFactory.phones[0]=new Phone(0,e.c);
                    case "missing-monitor" -> e.b.monitor=null;
                    case "new-monitor" ->
                        e.a.monitor=new DeviceStateMonitor(e.a,new FeatureFlags(){});
                    case "single-slot" -> PhoneFactory.phones=new Phone[]{e.a};
                    case "projection-event" ->
                        e.event(EVENT_AUTOMOTIVE_PROJECTION_STATE_CHANGED,true);
                }
                if (!change.equals("alarm")) e.c.resolver.setRaw(KEY,change.substring(1));
                else e.time(20000);
                e.low(false);
                e.clean();
                e.time(40000);
                stale.forEach(t->t.dispatch());
                notice.run();
                e.low(false);
            }
        }
        // Exercise the actual wake callback ahead of a queued setting change.
        Exercise e = new Exercise();
        e.screen(false);
        e.held();
        Runnable notice = e.c.resolver.queuedChange(KEY);
        e.time(29999);
        e.c.resolver.raw.put(KEY,"0");
        e.screen(true);
        notice.run();
        e.time(31000);
        e.low(false,false);
        e.clean();
    }

    void suppressed() {
        low(false);
        nominal(true);
        expect(dump().contains("mode=suppress policy=live-v5 defaultMode=stock"), "selected mode");
        expect(dump().contains("pending=true fired=0"), "pending suppressed hint");
        expect(dump().contains("last=SUPPRESS"), "suppression recorded");
        expect(a.listenerCount()>0 && b.listenerCount()>0, "precise call guards remain");
        expect(c.resolver.observerCount()==2,"two mode observers");
        expect(c.timers.jobs.isEmpty(), "no suppression timer");
    }

    static void suppression() {
        // Suppress is persistent and has no scheduled expiry, alarm dependency,
        // or side effect on unrelated indications or Android's nominal LOW.
        Exercise e = new Exercise("2",true);
        e.c.noAlarmLookup = true;
        e.screen(false);
        e.suppressed();
        e.time(30_001);
        e.suppressed();
        e.event(EVENT_WIFI_CONNECTION_CHANGED,true);
        e.event(EVENT_POWER_SAVE_MODE_CHANGED,true);
        e.c.resolver.set(KEY,2);
        e.time(86_400_000);
        e.suppressed();
        expect(e.a.mCi.filters.equals(List.of(32)), "unmodified filter");
        expect(e.a.mCi.save.equals(List.of(true)), "unmodified power save");
        e.screen(true);
        e.low(false,false);
        e.clean();
        expect(e.a.mCi.filters.equals(List.of(32,127)), "unmodified filter after wake");
        expect(e.dump().contains("pending=false fired=0 dropped=1"), "withdrawn suppression");
        e.screen(false);
        e.time(45000);
        e.low(false,false,false);
        e.c.resolver.set(KEY,0);
        e.low(false,false,false,true);
        e.clean();
        expect(e.dump().contains("restored=1 last=RESTORE"), "valid stock restore");

        // A screen-off hint already sent by Stock or Delay stays sent. The
        // next eligible transition uses the latest selection without reboot.
        for (String prior : List.of("0","1")) {
            e = new Exercise(prior,false);
            e.screen(false);
            e.time(31000);
            e.clean();
            int sent = e.a.mCi.low.size();
            expect(e.a.mCi.low.get(sent-1), "prior true");
            e.c.resolver.set(KEY,2);
            e.time(40000);
            e.clean();
            expect(e.a.mCi.low.size()==sent && e.b.mCi.low.size()==sent,"no replay or reversal");
            e.screen(true);
            e.screen(false);
            e.time(90000);
            for (Phone phone: List.of(e.a,e.b)) {
                expect(phone.mCi.low.subList(sent,phone.mCi.low.size()).equals(List.of(false,false)),
                       "new hold starts on next LOW");
            }
            e.screen(true);
            e.clean();
        }

        // Expired and active delays share their original elapsed-time origin
        // even when crossing the suppression mode multiple times.
        for (long delta : new long[]{0,1,8500,29999,30000,30001,3600000}) {
            e = new Exercise("2",false);
            e.screen(false);
            e.suppressed();
            e.time(delta);
            e.c.resolver.set(KEY,1);
            if (delta<30000) {
                e.low(false);
                expect(e.c.timers.jobs.size()==2,"delay armed from suppression");
                for (var job : e.c.timers.jobs) {
                    expect(job.due()==SystemClock.now+30000-delta,"original deadline retained");
                }
                e.time(29999-delta);
                e.low(false);
                e.time(1);
            }
            e.low(false,true);
            expect(e.dump().contains("fired=1") && e.dump().contains("last=FIRE"),"single delay");
            e.clean();
        }

        e = new Exercise();
        e.screen(false);
        e.time(7000);
        var initial = List.copyOf(e.c.timers.jobs);
        e.c.resolver.set(KEY,2);
        e.suppressed();
        e.time(3500);
        e.c.resolver.set(KEY,1);
        var second = List.copyOf(e.c.timers.jobs);
        expect(second.size()==2 && !second.equals(initial),"fresh timer callbacks");
        int prior = e.c.resolver.switchReads;
        initial.forEach(t->t.dispatch());
        expect(e.c.resolver.switchReads==prior,"stale callback rejected within same episode");
        expect(e.c.timers.jobs.equals(second),"new timers untouched");
        e.time(19499);
        e.low(false);
        e.c.resolver.set(KEY,2);
        e.time(20);
        second.forEach(t->t.dispatch());
        e.suppressed();
        e.c.resolver.set(KEY,1);
        e.low(false,true);
        e.clean();

        // A queued 30-second alarm must also honor a mode change before the
        // associated content observer is delivered.
        e = new Exercise();
        e.screen(false);
        Runnable notice = e.c.resolver.queuedChange(KEY);
        e.c.resolver.raw.put(KEY,"2");
        e.time(30000);
        e.suppressed();
        e.screen(true);
        notice.run();
        e.low(false,false);
        e.clean();

        // Missing settings and noncanonical values select Stock.
        for (String raw : new String[]{null,"0","02","2 ","+2","3","true","bad"}) {
            e = new Exercise("2",false);
            e.screen(false);
            e.time(60000);
            e.c.resolver.setRaw(KEY,raw);
            e.low(false,true);
            e.clean();
            expect(e.dump().contains("mode=stock"), "malformed mode defaults to stock");
        }
        e = new Exercise("2",false);
        e.screen(false);
        e.c.timers.fail=true;
        e.c.resolver.set(KEY,1);
        e.time(31000);
        e.low(false);
        e.clean();
        expect(e.dump().contains("errors=1"),"failed re-arm logged and dropped");
    }

    static void suppressionInterrupts() {
        // Unsafe conditions at admission pass the original transition through.
        for (String guard: List.of("offhook","emergency","sms","ecm","airplane","radio",
                "new-phone","unreadable","unobserved","register","disagree")) {
            Exercise e = new Exercise("2",false);
            switch (guard) {
                case "offhook" -> e.b.state=PhoneConstants.State.OFFHOOK;
                case "emergency" -> e.b.emergency=true;
                case "sms" -> e.a.emergencySms=true;
                case "ecm" -> e.a.ecm=true;
                case "airplane" -> e.c.resolver.set("airplane_mode_on",1);
                case "radio" -> e.a.radio=false;
                case "new-phone" -> PhoneFactory.phones[1]=new Phone(1,e.c);
                case "unreadable" -> e.c.resolver.failSwitchRead=true;
                case "unobserved" -> e.c.resolver.failObserve=true;
                case "register" -> e.b.failRegistration=true;
                case "disagree" -> {
                    Context other=new Context();
                    other.resolver.set(KEY,1);
                    other.display.display.lit=false;
                    other.power.interactive=false;
                    other.resolver.set("airplane_mode_on",0);
                    e.b.context=other;
                }
            }
            e.screen(false);
            e.low(true);
            e.clean();
        }
        // Keep Android's own RIL resynchronization intact. A queued observer
        // or old call event must not send anything beyond that stock replay.
        for (int event:new int[]{EVENT_RIL_CONNECTED,EVENT_RADIO_AVAILABLE}) {
            Exercise e = new Exercise("2",false);
            e.screen(false);
            e.suppressed();
            Runnable old = e.c.resolver.queuedChange(KEY);
            Runnable call = e.a.queuedCall();
            e.event(event,false);
            e.low(false,true);
            e.clean();
            e.c.resolver.set(KEY,0);
            call.run();
            old.run();
            e.low(false,true);
            expect(e.a.mCi.save.equals(List.of(false)) && e.b.mCi.charging.equals(List.of(false)),
                   "stock resynchronization");
        }
        for (int event : new int[]{EVENT_CHARGING_STATE_CHANGED,EVENT_TETHERING_STATE_CHANGED}) {
            Exercise e = new Exercise("2",false);
            e.screen(false);
            e.suppressed();
            e.event(event,true);
            e.c.resolver.set(KEY,0);
            e.low(false,false);
            e.clean();
        }
        for (int id:new int[]{0,1}) {
            Exercise e = new Exercise("2",false);
            e.screen(false);
            e.suppressed();
            Phone p = id==0 ? e.a : e.b;
            p.call(PhoneConstants.State.RINGING);
            p.call(PhoneConstants.State.IDLE);
            e.c.resolver.set(KEY,0);
            e.low(false);
            e.clean();
            e = new Exercise("2",false);
            e.screen(false);
            e.suppressed();
            p = id==0 ? e.a : e.b;
            p.radio=false;
            p.monitor.obtainMessage(EVENT_RADIO_OFF_OR_NOT_AVAILABLE).sendToTarget();
            e.c.resolver.set(KEY,0);
            e.low(false);
            e.clean();
        }
    }

    static void patched() {
        // The original screen listener and message handler perform the transition.
        Exercise e = new Exercise();
        e.screen(false);
        e.held();
        expect(e.a.mCi.filters.equals(List.of(32)), "filter changed on OFF");
        expect(e.a.interval==10000, "cell-info interval changed on OFF");
        e.time(29999);
        e.low(false);
        e.screen(false);
        e.event(EVENT_WIFI_CONNECTION_CHANGED,true);
        e.event(EVENT_POWER_SAVE_MODE_CHANGED,true);
        expect(e.a.mCi.save.equals(List.of(true)), "power-save unaffected");
        e.low(false);
        e.time(1);
        e.low(false,true);
        e.clean();
        expect(e.dump().contains("pending=false fired=1"),"fire dump");
        e.screen(true);
        e.low(false,true,false);
        e.nominal(false);
        expect(e.a.mCi.filters.equals(List.of(32,127)), "filter restored on ON");

        // A queued callback from a canceled cycle must never fire a newer request.
        e = new Exercise();
        e.screen(false);
        e.held();
        var stale = List.copyOf(e.c.timers.jobs);
        var queuedCall = e.b.queuedCall();
        e.time(8000);
        e.screen(true);
        e.nominal(false);
        e.low(false,false);
        e.clean();
        expect(e.dump().contains("pending=false fired=0 dropped=1"),"cancellation dump");
        expect(e.c.timers.jobs.isEmpty(), "cancel alarms on wake");
        e.time(1000);
        e.screen(false);
        e.time(21000);
        stale.forEach(t->t.dispatch());
        queuedCall.run();
        e.low(false,false,false);
        e.time(9000);
        e.low(false,false,false,true);

        // Wake, charging and tethering all withdraw nominal LOW.
        for (int event:new int[]{EVENT_CHARGING_STATE_CHANGED,EVENT_TETHERING_STATE_CHANGED}) {
            e = new Exercise();
            e.screen(false);
            e.held();
            if (event==EVENT_CHARGING_STATE_CHANGED) e.c.battery.charging=true;
            e.event(event,true);
            e.nominal(false);
            e.time(45000);
            e.low(false,false);
            expect(e.c.timers.jobs.isEmpty(),"cancel on state change");
            if (event==EVENT_CHARGING_STATE_CHANGED) expect(e.a.mCi.charging.equals(List.of(true)), "charging unaffected");
        }

        // The independent radio-off request must be immediate.
        e = new Exercise();
        e.a.radio = e.b.radio = false;
        e.event(EVENT_RADIO_OFF_OR_NOT_AVAILABLE,false);
        e.low(true);
        expect(e.c.timers.jobs.isEmpty(), "radio-off pass-through");

        // A reset replays nominal LOW and invalidates any old callback.
        for (int event:new int[]{EVENT_RIL_CONNECTED,EVENT_RADIO_AVAILABLE}) {
            e = new Exercise();
            e.screen(false);
            e.held();
            stale = List.copyOf(e.c.timers.jobs);
            e.event(event,false);
            e.low(false,true);
            e.nominal(true);
            e.clean();
            expect(e.c.timers.jobs.isEmpty(),"no timers after radio reset");
            e.time(31000);
            stale.forEach(t->t.dispatch());
            e.low(false,true);
            expect(e.a.mCi.save.equals(List.of(false)) && e.a.mCi.charging.equals(List.of(false)), "stock replay");
        }

        // A call on the other phone ID invalidates a pending delivery.
        e = new Exercise();
        e.screen(false);
        e.held();
        e.b.call(PhoneConstants.State.RINGING);
        e.b.call(PhoneConstants.State.IDLE);
        e.time(35000);
        e.low(false);
        e.clean();
        expect(e.c.timers.jobs.isEmpty(), "cross-slot call cancellation");

        // Guards apply at the LOW edge and again at callback time.
        for (String guard:List.of("call","emergency","sms","ecm","airplane","alarm",
                "missing-slot","wrong-order","missing-monitor","registration-error","no-phones")) {
            e = new Exercise();
            switch(guard) {
                case "call" -> e.b.state=PhoneConstants.State.OFFHOOK;
                case "emergency" -> e.b.emergency=true;
                case "sms" -> e.a.emergencySms=true;
                case "ecm" -> e.a.ecm=true;
                case "airplane" -> e.c.resolver.set("airplane_mode_on",1);
                case "alarm" -> e.c.timers.fail=true;
                case "missing-slot" -> PhoneFactory.phones=new Phone[]{e.a};
                case "wrong-order" -> PhoneFactory.phones=new Phone[]{e.b,e.a};
                case "missing-monitor" -> e.b.monitor=null;
                case "no-phones" -> PhoneFactory.phones=null;
                case "registration-error" -> e.b.failRegistration=true;
            }
            e.screen(false);
            e.low(true);
            e.clean();
            expect(e.c.timers.jobs.isEmpty(),"pass-through on "+guard);
        }
        e = new Exercise();
        e.screen(false);
        e.held();
        e.c.power.interactive=true;
        e.time(30001);
        e.low(false);
        e = new Exercise();
        e.screen(false);
        e.held();
        e.c.battery.charging=true;
        e.time(30001);
        e.low(false);
        e.clean();
        for (String change:List.of("replaced","absent","emergencySms","airplane","call")) {
            e = new Exercise();
            e.screen(false);
            e.held();
            switch(change) {
                case "replaced" -> PhoneFactory.phones[1]=new Phone(1,e.c);
                case "absent" -> PhoneFactory.phones=null;
                case "emergencySms" -> e.b.emergencySms=true;
                case "airplane" -> e.c.resolver.set("airplane_mode_on",1);
                case "call" -> e.b.state=PhoneConstants.State.RINGING;
            }
            e.time(30001);
            e.low(false);
            e.clean();
        }

        // Early callback re-arms against the original deadline. Legacy keys have no effect.
        e = new Exercise();
        e.screen(false);
        e.held();
        e.time(15000);
        e.c.resolver.set(OLD_KEY,0);
        for (var job:List.copyOf(e.c.timers.jobs)) {
            e.c.timers.jobs.remove(job);
            job.dispatch();
        }
        e.time(14999);
        e.low(false);
        e.time(1);
        e.low(false,true);
        e.clean();
        e.screen(true);
        e.screen(false);
        e.low(false,true,false,false);
        e.c.resolver.set(OLD_KEY,1);
        e.time(31000);
        e.low(false,true,false,false,true);
        e.clean();
        expect(e.c.resolver.switchReads>=8, "live setting rechecked across LOW edges");

        // Suspend advances elapsedRealtime. A late alarm may fire once only.
        e = new Exercise();
        e.screen(false);
        e.held();
        stale = List.copyOf(e.c.timers.jobs);
        e.time(30875);
        stale.forEach(t->t.dispatch());
        e.low(false,true);
        expect(e.c.timers.jobs.isEmpty(),"one-time delivery");

        // The first monitor to observe radio loss must cancel the sibling's
        // listener too, even if nominal LOW remains true on both.
        e = new Exercise();
        e.screen(false);
        e.held();
        stale = List.copyOf(e.c.timers.jobs);
        e.b.radio = false;
        e.b.monitor.obtainMessage(EVENT_RADIO_OFF_OR_NOT_AVAILABLE).sendToTarget();
        expect(e.c.timers.jobs.isEmpty(), "cross-slot radio-off cancellation");
        e.time(31000);
        stale.forEach(t->t.dispatch());
        e.low(false);

        // Consecutive episodes on the same two DSM instances. Half are
        // shorter than 30 seconds and half have a late alarm delivery.
        e = new Exercise();
        var expected = new java.util.ArrayList<Boolean>();
        for (int i=0; i<100; i++) {
            e.screen(false);
            expected.add(false);
            boolean shortCycle=(i%2)==0;
            e.time(shortCycle ? 7500L : 30421L);
            if (!shortCycle) expected.add(true);
            e.screen(true);
            expected.add(false);
            e.low(expected.toArray(new Boolean[0]));
            e.clean();
            expect(e.c.timers.jobs.isEmpty(),"timer retained after episode "+i);
            e.time(12000);
        }
    }

    public static void main(String[] args) {
        if (args[0].equals("wrong-model")) Build.MODEL="other";
        if (args[0].equals("wrong-device")) Build.DEVICE="other";
        if (args[0].equals("wrong-product")) Build.PRODUCT="other";
        if (args[0].equals("patched")) {
            settingGate();
            firstBoot();
            liveSwitch();
            guardedDelivery();
            suppression();
            suppressionInterrupts();
            patched();
        } else {
            for (String choice : List.of("1","2")) {
                Exercise e = new Exercise(choice,true);
                stock(e);
                expect(e.c.resolver.switchReads==0, "product gate before switch read");
                expect(!e.dump().contains("PDX_LOW30"), "no policy outside target build");
            }
        }
        System.out.println("PASS | "+checks+" full DeviceStateMonitor host assertions ("+args[0]+", fake Android services)");
    }
}
