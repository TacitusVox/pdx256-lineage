// SPDX-License-Identifier: GPL-2.0-only
package org.pdx256.modemswitch;

import static org.junit.Assert.*;

import android.Manifest;
import android.app.Activity;
import android.app.Notification;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.os.FileObserver;
import android.os.Looper;
import android.os.SystemClock;
import android.os.UserManager;
import android.provider.Settings;
import android.service.quicksettings.Tile;
import android.view.InputDevice;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.LinearLayout;
import android.widget.Switch;
import android.widget.TextView;
import java.io.File;
import java.nio.file.Files;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.Shadows;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.Implementation;
import org.robolectric.annotation.Implements;
import org.robolectric.annotation.RealObject;
import org.robolectric.util.ReflectionHelpers;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 36, qualifiers = "w411dp-h914dp-420dpi", shadows = AppTest.Observers.class)
public class AppTest {
    static final int GREY = Tile.STATE_INACTIVE;
    static final int COLOR = Tile.STATE_ACTIVE;
    static final int DEAD = Tile.STATE_UNAVAILABLE;
    static final String FAILED =
            "Off after a fault, no emergency calls. Restart the phone, then switch it on again.";
    static final String STUCK = "Still on. It is off after a restart of the phone.";
    static final String SILENT = "No answer from the add-on. Restart the phone.";

    /** The script's line; the text; the tile, its icon and what a tap does; the page's switch. */
    static final Object[][] ALL = {
        {"off offline", "Off, no emergency calls", GREY, R.drawable.ic_modem_off, "on", "off"},
        {"off failed", FAILED, GREY, R.drawable.ic_modem_fault, "on", "off"},
        {"on running 0", "On", COLOR, R.drawable.ic_modem, "page", "ON"},
        {"on running 1", "On, crashed once", COLOR, R.drawable.ic_modem, "page", "ON"},
        {"on running 36", "On, crashed 36 times", COLOR, R.drawable.ic_modem, "page", "ON"},
        {"on crashed 2", "Crashed, starts again", COLOR, R.drawable.ic_modem_fault, "page", "ON"},
        {"on offline 2", "Crashed, starts again", COLOR, R.drawable.ic_modem_fault, "page", "ON"},
        {"off running", STUCK, COLOR, R.drawable.ic_modem_fault, "page", "ON"},
        {"off crashed", STUCK, COLOR, R.drawable.ic_modem_fault, "page", "ON"},
        {"on busy", "Switching on…", DEAD, R.drawable.ic_modem, "", "ON, dead"},
        {"off busy", "Switching off…", DEAD, R.drawable.ic_modem, "", "off, dead"},
        {"", "No answer yet", DEAD, R.drawable.ic_modem, "", "off, dead"},
        {"off", "No answer yet", DEAD, R.drawable.ic_modem, "", "off, dead"},
        {"on running 3 4", "No answer yet", DEAD, R.drawable.ic_modem, "", "off, dead"},
        {"on unknown 0", "No answer yet", DEAD, R.drawable.ic_modem, "", "off, dead"},
    };

    Context context = RuntimeEnvironment.getApplication();

    @Before
    public void nobodyListens() {
        Observers.LISTENING.clear();
    }

    File file(String name) {
        return new File(context.createDeviceProtectedStorageContext().getFilesDir(), name);
    }

    String read(String name) throws Exception {
        return new String(Files.readAllBytes(file(name).toPath())).trim();
    }

    static void pass(long seconds) {
        Shadows.shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(seconds));
    }

    /** Android tells an observer about the files and events it asked for, while it listens. */
    @Implements(FileObserver.class)
    public static class Observers {
        static final Map<FileObserver, Observers> LISTENING = new LinkedHashMap<>();
        @RealObject FileObserver observer;
        List<File> files;
        int events;

        @Implementation
        protected void __constructor__(List<File> files, int events) {
            this.files = files;
            this.events = events;
        }

        @Implementation
        protected void startWatching() {
            LISTENING.put(observer, this);
        }

        @Implementation
        protected void stopWatching() {
            LISTENING.remove(observer);
        }
    }

    /** Writes what the script would. */
    void script(String line) throws Exception {
        Files.write(file("state").toPath(), (line + "\n").getBytes());
        for (Observers one : List.copyOf(Observers.LISTENING.values())) {
            if (one.files.contains(file("state")) && (one.events & FileObserver.CLOSE_WRITE) != 0) {
                one.observer.onEvent(FileObserver.CLOSE_WRITE, null);
            }
        }
        pass(0);
    }

    /** A tap as Android's panel handles it: what the script is asked, "page", or nothing. */
    String tap(ModemTile service) throws Exception {
        Files.write(file("want").toPath(), new byte[0]);
        Tile tile = service.getQsTile();
        if (tile.getState() == DEAD) return "";
        PendingIntent page = tile.getActivityLaunchForClick();
        if (page == null) {
            service.onClick();
            return read("want");
        }
        assertEquals(new ComponentName(context, ModemActivity.class),
                Shadows.shadowOf(page).getSavedIntent().getComponent());
        return "page";
    }

    ModemTile tile() {
        ModemTile service = Robolectric.buildService(ModemTile.class).create().get();
        service.onStartListening();
        return service;
    }

    static String subtitle(ModemTile service) {
        return service.getQsTile().getSubtitle().toString();
    }

    static LinearLayout page(Activity activity) {
        ViewGroup scroll = (ViewGroup) ((ViewGroup) activity.findViewById(android.R.id.content)).getChildAt(0);
        return (LinearLayout) scroll.getChildAt(0);
    }

    static Switch power(Activity activity) {
        return (Switch) page(activity).getChildAt(0);
    }

    static String text(Activity activity) {
        return ((TextView) page(activity).getChildAt(1)).getText().toString();
    }

    static void touch(View root, int action, long since, long now, float x, float y) {
        MotionEvent event = MotionEvent.obtain(since, now, action, x, y, 0);
        event.setSource(InputDevice.SOURCE_TOUCHSCREEN);
        root.dispatchTouchEvent(event);
        event.recycle();
        pass(0);
    }

    /** A finger pulls the switch to the right (1) or to the left (-1). */
    static void pull(Activity activity, int side) {
        Switch power = power(activity);
        int left = ReflectionHelpers.getField(power, "mSwitchLeft");
        int thumb = ReflectionHelpers.getField(power, "mThumbWidth");
        int offset = ReflectionHelpers.callInstanceMethod(power, "getThumbOffset");
        int[] at = new int[2];
        power.getLocationInWindow(at);
        float x = at[0] + left + offset + thumb / 2f;
        float y = at[1] + power.getHeight() / 2f;
        View root = activity.getWindow().getDecorView();
        long now = SystemClock.uptimeMillis();
        touch(root, MotionEvent.ACTION_DOWN, now, now, x, y);
        for (int step = 1; step <= 12; step++) {
            touch(root, MotionEvent.ACTION_MOVE, now, now + step * 16, x + side * step * 8, y);
        }
        touch(root, MotionEvent.ACTION_UP, now, now + 210, x + side * 96, y);
    }

    @Test
    public void theTileInEveryState() throws Exception {
        ModemTile service = tile();
        for (Object[] row : ALL) {
            script((String) row[0]);
            Tile tile = service.getQsTile();
            assertEquals((String) row[0], row[1], subtitle(service));
            assertEquals((String) row[0], row[1], tile.getStateDescription().toString());
            assertEquals((String) row[0], row[2], tile.getState());
            assertEquals((String) row[0], row[3], tile.getIcon().getResId());
            assertEquals((String) row[0], row[4], tap(service));
        }
        service.onStopListening();
        service.onStopListening();
        script("on running 7");
        assertEquals("nobody looks any more", "No answer yet", subtitle(service));
    }

    @Test
    public void thePageInEveryState() throws Exception {
        try (var controller = Robolectric.buildActivity(ModemActivity.class)) {
            Activity activity = controller.setup().get();
            for (Object[] row : ALL) {
                script((String) row[0]);
                Switch power = power(activity);
                assertEquals((String) row[0], row[1], text(activity));
                assertEquals((String) row[0], row[5],
                        (power.isChecked() ? "ON" : "off") + (power.isEnabled() ? "" : ", dead"));
            }
            assertEquals("showing a state asks for nothing", "", read("want"));
        }
    }

    @Test
    public void theLockScreenNeedsNoPinForOn() throws Exception {
        ModemTile service = tile();
        script("off offline");
        Shadows.shadowOf(service).setLocked(true);
        assertEquals("on", tap(service));
        assertTrue("nobody was asked to unlock", service.isLocked());
    }

    @Test
    public void somebodyLooks() throws Exception {
        ModemTile service = Robolectric.buildService(ModemTile.class).create().get();
        assertEquals("the script waits for these", "",
                read("want") + read("look") + read("state"));
        service.onStartListening();
        assertEquals("look", read("look"));
        service.onStopListening();
        Files.write(file("look").toPath(), new byte[0]);
        try (var controller = Robolectric.buildActivity(ModemActivity.class)) {
            controller.setup();
            assertEquals("look", read("look"));
        }
    }

    @Test
    public void airplaneModeWhileThePanelIsOpen() throws Exception {
        ModemTile service = tile();
        script("on running 0");
        Settings.Global.putInt(context.getContentResolver(), Settings.Global.AIRPLANE_MODE_ON, 1);
        context.sendBroadcast(new Intent(Intent.ACTION_AIRPLANE_MODE_CHANGED));
        pass(0);
        assertEquals("On, airplane mode", subtitle(service));
    }

    @Test
    public void nobodyAnswers() throws Exception {
        ModemTile service = tile();
        pass(14);
        assertEquals("No answer yet", subtitle(service));
        pass(2);
        assertEquals(SILENT, subtitle(service));
        assertEquals("", tap(service));
        // The script is there after all.
        script("off offline");
        pass(60);
        assertEquals("Off, no emergency calls", subtitle(service));
        // To switch takes longer than to answer.
        script("on busy");
        pass(170);
        assertEquals("Switching on…", subtitle(service));
        pass(20);
        assertEquals(SILENT, subtitle(service));
    }

    @Test
    public void thePageAsksAndGoesBackToTheTruth() throws Exception {
        try (var controller = Robolectric.buildActivity(ModemActivity.class)) {
            Activity activity = controller.setup().get();
            script("off offline");
            pull(activity, 1);
            assertTrue(power(activity).isChecked());
            assertEquals("on", read("want"));
            pass(4);
            assertFalse("nobody answered, so it is still off", power(activity).isChecked());
            assertEquals("Off, no emergency calls", text(activity));
            pass(12);
            assertEquals(SILENT, text(activity));

            script("on running 0");
            pull(activity, -1);
            assertEquals("off", read("want"));
            script("off busy");
            script("off offline");
            power(activity).performClick();
            assertEquals("on", read("want"));
        }
    }

    @Test
    public void onlyTheOwnerCanSwitch() throws Exception {
        Shadows.shadowOf(context.getSystemService(UserManager.class)).setIsSystemUser(false);
        ModemTile service = tile();
        assertEquals("Only the owner of the phone can switch the modem.", subtitle(service));
        assertEquals("", tap(service));
        service.onStopListening();
        try (var controller = Robolectric.buildActivity(ModemActivity.class)) {
            Activity activity = controller.setup().get();
            assertEquals(subtitle(service), text(activity));
            assertFalse(power(activity).isEnabled());
        }
    }

    /** The add-on calls after every change. */
    Notification notice(String line) throws Exception {
        Files.write(file("state").toPath(), (line + "\n").getBytes());
        new Notice().onReceive(context, new Intent());
        return Shadows.shadowOf(context.getSystemService(NotificationManager.class)).getNotification(1);
    }

    @Test
    public void theNoticeWhileThereAreNoEmergencyCalls() throws Exception {
        new Notice().onReceive(context, new Intent());
        assertTrue("the script waits for these",
                file("state").exists() && file("want").exists() && file("look").exists());
        Notification off = notice("off offline");
        assertEquals("Modem off: no emergency calls", off.extras.getString(Notification.EXTRA_TITLE));
        assertTrue(off.extras.getString(Notification.EXTRA_TEXT).startsWith("No calls, texts"));
        // On the lock screen for everybody, and it stays there.
        assertEquals(Notification.VISIBILITY_PUBLIC, off.visibility);
        assertTrue((off.flags & Notification.FLAG_ONGOING_EVENT) != 0);
        var channel = context.getSystemService(NotificationManager.class)
                .getNotificationChannel(off.getChannelId());
        assertEquals(NotificationManager.IMPORTANCE_DEFAULT, channel.getImportance());
        assertNull(channel.getSound());
        assertEquals(new ComponentName(context, ModemActivity.class),
                Shadows.shadowOf(off.contentIntent).getSavedIntent().getComponent());

        Intent button = Shadows.shadowOf(off.actions[0].actionIntent).getSavedIntent();
        assertEquals("Switch on", off.actions[0].title.toString());
        assertFalse(off.actions[0].isAuthenticationRequired());
        assertEquals(new ComponentName(context, Notice.class), button.getComponent());
        new Notice().onReceive(context, button);
        assertEquals("on", read("want"));

        Notification switching = notice("on busy");
        assertTrue(switching.extras.getString(Notification.EXTRA_TEXT).contains("can take a minute"));
        assertNull(switching.actions);
        Notification failed = notice("off failed");
        assertTrue(failed.extras.getString(Notification.EXTRA_TEXT).contains("Restart the phone"));
        assertEquals(1, failed.actions.length);
        for (String line : new String[] {"on running 0", "on crashed 3", "off running", "off busy", ""}) {
            assertNotNull(notice("off offline"));
            assertNull(line, notice(line));
        }
    }

    @Test
    public void whoMayCallWhat() throws Exception {
        PackageManager packages = context.getPackageManager();
        var tile = packages.getServiceInfo(new ComponentName(context, ModemTile.class), 0);
        assertEquals(Manifest.permission.BIND_QUICK_SETTINGS_TILE, tile.permission);
        var notice = packages.getReceiverInfo(new ComponentName(context, Notice.class), 0);
        assertFalse(notice.exported);
        // Before the first unlock too.
        assertTrue(tile.directBootAware && notice.directBootAware);
        PackageInfo app = packages.getPackageInfo(
                context.getPackageName(), PackageManager.GET_PERMISSIONS);
        assertArrayEquals(new String[] {Manifest.permission.POST_NOTIFICATIONS}, app.requestedPermissions);
    }
}
