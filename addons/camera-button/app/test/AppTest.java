// SPDX-License-Identifier: GPL-2.0-only
package org.pdx256.camerabutton;

import static org.junit.Assert.*;
import static org.robolectric.Shadows.shadowOf;

import android.app.Activity;
import android.content.Context;
import android.content.ContextWrapper;
import android.content.Intent;
import android.hardware.camera2.CameraManager;
import android.os.Handler;
import android.os.Looper;
import android.os.Message;
import android.os.Messenger;
import android.os.PowerManager;
import android.os.RemoteException;
import android.os.SystemClock;
import android.os.SystemProperties;
import android.os.VibrationAttributes;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.os.vibrator.PrebakedSegment;
import android.provider.Settings;
import android.view.KeyEvent;
import android.view.ViewConfiguration;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;

import com.android.internal.util.ScreenshotHelper;
import com.android.internal.util.ScreenshotRequest;

import java.time.Duration;
import java.util.List;

import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import org.robolectric.shadow.api.Shadow;
import org.robolectric.shadows.ShadowCameraCharacteristics;
import org.robolectric.shadows.ShadowCameraManager;
import org.robolectric.shadows.ShadowPowerManager;
import org.robolectric.shadows.ShadowApplication;
import org.robolectric.shadows.ShadowSystemClock;
import org.robolectric.shadows.ShadowVibrator;
import org.robolectric.util.ReflectionHelpers;
import org.robolectric.util.ReflectionHelpers.ClassParameter;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 36, qualifiers = "w411dp-h914dp-420dpi")
public class AppTest {
    static final int CAMERA = KeyEvent.KEYCODE_CAMERA;
    static final int FOCUS = KeyEvent.KEYCODE_FOCUS;
    static final int DOWN = KeyEvent.ACTION_DOWN;
    static final int UP = KeyEvent.ACTION_UP;
    static final long SHORT = 120;
    static final long OPENING = 2000;
    static final long CHANGING = 1000;
    static final long TEN_MINUTES = 10 * 60 * 1000;
    final long LONG = ViewConfiguration.getLongPressTimeout() + 200;

    final Context context = RuntimeEnvironment.getApplication();
    final ShadowApplication app = shadowOf(RuntimeEnvironment.getApplication());
    final PowerManager power = context.getSystemService(PowerManager.class);
    final ShadowCameraManager cameras =
            Shadow.extract(context.getSystemService(CameraManager.class));
    final ShadowVibrator vibrator = Shadow.extract(context.getSystemService(Vibrator.class));
    KeyHandler handler;
    long halfPress;
    long press;
    int screenshots;

    /** Stands in for the system bar's screenshot service. */
    final Messenger service = new Messenger(new Handler(Looper.getMainLooper()) {
        @Override
        public void handleMessage(Message message) {
            ScreenshotRequest request = (ScreenshotRequest) message.obj;
            assertEquals(WindowManager.TAKE_SCREENSHOT_FULLSCREEN, request.getType());
            assertEquals(WindowManager.ScreenshotSource.SCREENSHOT_KEY_OTHER, request.getSource());
            screenshots++;
            try {
                message.replyTo.send(Message.obtain(
                        null, ScreenshotHelper.SCREENSHOT_MSG_PROCESS_COMPLETE));
            } catch (RemoteException e) {
                throw new AssertionError(e);
            }
        }
    });

    @Before
    public void phone() throws Exception {
        set("camera_launch", 1);
        Settings.Secure.putInt(context.getContentResolver(), Settings.Secure.USER_SETUP_COMPLETE, 1);
        light(true);
        app.setComponentNameAndServiceForBindService(null, service.getBinder());
        cameras.addCamera("0", ShadowCameraCharacteristics.newCameraCharacteristics());
        start();
    }

    /** Android's core process starts, and LineageOS makes the handler in it. */
    void start() {
        handler = new KeyHandler(context);
        after(CHANGING);
    }

    void set(String name, int value) {
        Settings.System.putInt(context.getContentResolver(), name, value);
    }

    boolean isSet(String name) {
        return Settings.System.getInt(context.getContentResolver(), name, 0) == 1;
    }

    /** An app opens or closes a camera. */
    void use(String id, boolean on) {
        ReflectionHelpers.callInstanceMethod(cameras,
                on ? "triggerOnCameraUnavailable" : "triggerOnCameraAvailable",
                ClassParameter.from(String.class, id));
        after(0);
    }

    void light(boolean on) {
        shadowOf(power).turnScreenOn(on);
    }

    static void after(long milliseconds) {
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(milliseconds));
    }

    /** Sends one key the way LineageOS does. True if the handler took it. */
    boolean key(int code, int action, int repeat, int flags) {
        KeyEvent event = new KeyEvent(code == FOCUS ? halfPress : press, SystemClock.uptimeMillis(),
                action, code, repeat, 0, 0, 0, flags);
        KeyEvent left = handler.handleKeyEvent(event);
        if (left == null) return true;
        assertSame("a key that is left has to be the same one", event, left);
        // LineageOS lights the phone before it asks again.
        if (action == DOWN && (code == FOCUS || code == CAMERA) && isSet("camera_wake_screen")) light(true);
        assertSame("the same answer when asked again", event, handler.handleKeyEvent(event));
        return false;
    }

    /** All the way down. The button is always half pressed first, which is a key of its own. */
    boolean down() {
        after(50);
        halfPress = SystemClock.uptimeMillis();
        assertFalse(key(FOCUS, DOWN, 0, 0));
        after(10);
        press = SystemClock.uptimeMillis();
        return key(CAMERA, DOWN, 0, 0);
    }

    boolean up() {
        boolean taken = key(CAMERA, UP, 0, 0);
        assertFalse(key(FOCUS, UP, 0, 0));
        return taken;
    }

    /** What the phone did since the last call: "click", "buzz", "camera", "screenshot" or nothing. */
    String done() {
        after(0);
        StringBuilder done = new StringBuilder();
        List<Object> buzz = ReflectionHelpers.getStaticField(
                ShadowVibrator.class, "vibrationEffectSegments");
        for (Object part : buzz) {
            assertEquals(VibrationAttributes.USAGE_HARDWARE_FEEDBACK, ((VibrationAttributes)
                    vibrator.getVibrationAttributesFromLastVibration()).getUsage());
            switch (((PrebakedSegment) part).getEffectId()) {
                case VibrationEffect.EFFECT_CLICK -> done.append("click ");
                case VibrationEffect.EFFECT_HEAVY_CLICK -> done.append("buzz ");
                default -> fail("another buzz: " + part);
            }
        }
        ShadowVibrator.reset();
        for (Intent intent : app.getBroadcastIntents()) {
            String action = intent.getAction();
            if (action.equals("lineageos.intent.action.SCREEN_CAMERA_GESTURE")) done.append("camera ");
            else assertTrue(action, action.startsWith("android.intent.action.SCREEN_"));
        }
        app.clearBroadcastIntents();
        for (Intent started; (started = app.getNextStartedService()) != null; ) {
            assertEquals("com.android.systemui.screenshot.TakeScreenshotService",
                    started.getComponent().getClassName());
        }
        for (; screenshots > 0; screenshots--) done.append("screenshot ");
        assertTrue("the service is let go again", app.getBoundServiceConnections().isEmpty());
        return done.toString().trim();
    }

    /** Taken or left, and what came of it: a press of this length. */
    String press(long milliseconds) {
        boolean taken = down();
        after(milliseconds);
        String held = done();
        assertEquals("taken as a whole or not at all", taken, up());
        String released = done();
        after(2000);
        assertEquals("nothing may follow later", "", done());
        return (taken ? "taken: " : "left: ") + held + "|" + released;
    }

    @Test
    public void holdOpensTheCameraWhileTheButtonIsDown() {
        assertEquals("taken: buzz camera|", press(LONG));
        assertEquals("again", "taken: buzz camera|", press(LONG));
    }

    @Test
    public void quickPressTakesAScreenshot() {
        assertEquals("taken: |click screenshot", press(SHORT));
        assertEquals("again", "taken: |click screenshot", press(SHORT));
        assertEquals("taken: buzz camera|", press(LONG));
    }

    @Test
    public void repeatsAndASecondReleaseAddNothing() {
        assertTrue(down());
        after(SHORT);
        assertTrue(key(CAMERA, DOWN, 1, 0));
        assertTrue(up());
        assertTrue(up());
        assertEquals("click screenshot", done());
        assertTrue(down());
        after(LONG);
        assertTrue(key(CAMERA, DOWN, 1, 0));
        assertTrue(key(CAMERA, DOWN, 2, 0));
        assertEquals("buzz camera", done());
        assertTrue(up());
        after(LONG);
        assertEquals("", done());
    }

    @Test
    public void aCancelledPressDoesNothing() {
        assertTrue(down());
        after(SHORT);
        assertTrue(key(CAMERA, UP, 0, KeyEvent.FLAG_CANCELED));
        after(LONG);
        assertEquals("", done());
    }

    @Test
    public void aPressWithoutReleaseDoesNotSpoilTheNext() {
        assertTrue(down());
        after(SHORT);
        assertEquals("taken: |click screenshot", press(SHORT));
        assertTrue(down());
        after(SHORT);
        assertEquals("one buzz, not two", "taken: buzz camera|", press(LONG));
        assertTrue(down());
        after(LONG);
        assertEquals("buzz camera", done());
        after(OPENING);
        assertEquals("taken: buzz camera|", press(LONG));
    }

    /** The key's own times count, not when Android gets round to it. */
    @Test
    public void aHoldStaysAHoldWhileAndroidIsBusy() {
        assertTrue(down());
        ShadowSystemClock.advanceBy(Duration.ofMillis(LONG));
        assertTrue(up());
        assertEquals("buzz camera", done());
        after(OPENING);
        assertEquals("taken: |click screenshot", press(SHORT));
    }

    @Test
    public void theCameraAppKeepsItsShutter() {
        use("0", true);
        assertEquals("left: |", press(SHORT));
        assertEquals("left: |", press(LONG));

        // A press that began in the camera app stays there, even if the camera closes.
        assertFalse(down());
        use("0", false);
        after(LONG);
        assertFalse(up());
        assertEquals("", done());
        after(CHANGING);

        // The press that opened the camera must not go on in it.
        assertTrue(down());
        after(LONG);
        use("0", true);
        after(SHORT);
        assertTrue(key(CAMERA, DOWN, 1, 0));
        assertTrue(up());
        assertEquals("buzz camera", done());
    }

    /** Hold, let go, press again for the photo: the camera app may not have its camera yet. */
    @Test
    public void theCameraAppHasItsShutterFromTheStart() {
        assertTrue(down());
        after(LONG);
        assertTrue(up());
        assertEquals("buzz camera", done());
        assertFalse(down());
        after(SHORT);
        assertFalse(up());
        assertEquals("", done());
        after(OPENING);
        assertEquals("no camera app came of it", "taken: |click screenshot", press(SHORT));
    }

    /** One camera closes before the next one opens. */
    @Test
    public void theCameraAppKeepsItsShutterWhileItChangesTheLens() throws Exception {
        cameras.addCamera("3", ShadowCameraCharacteristics.newCameraCharacteristics());
        use("0", true);
        use("0", false);
        assertEquals("left: |", press(SHORT));
        use("3", true);
        assertEquals("left: |", press(SHORT));
        use("3", false);
        after(CHANGING);
        assertEquals("the app is gone", "taken: |click screenshot", press(SHORT));

        // A camera that closes does not cut short the time the camera app has for its start.
        assertTrue(down());
        after(LONG);
        use("0", true);
        use("0", false);
        assertTrue(up());
        assertEquals("buzz camera", done());
        after(CHANGING + 200);
        assertFalse(down());
        assertFalse(up());
    }

    /** Android calls it unavailable as well, and never available again. */
    @Test
    public void anUnpluggedCameraIsNotInUse() throws Exception {
        cameras.addCamera("7", ShadowCameraCharacteristics.newCameraCharacteristics());
        after(CHANGING);
        assertEquals("taken: |click screenshot", press(SHORT));
        use("7", true);
        assertEquals("left: |", press(SHORT));
        cameras.removeCamera("7");
        after(0);
        assertEquals("taken: |click screenshot", press(SHORT));
        assertEquals("taken: buzz camera|", press(LONG));
        use("0", true);
        assertEquals("left: |", press(SHORT));
    }

    @Test
    public void eachPartHasItsOwnSwitch() {
        QuickPress.set(context, false);
        assertEquals("taken: |", press(SHORT));
        assertEquals("taken: buzz camera|", press(LONG));
        set("camera_launch", 0);
        assertEquals("left: |", press(SHORT));
        assertEquals("left: |", press(LONG));
        QuickPress.set(context, true);
        assertEquals("taken: |click screenshot", press(SHORT));
        assertEquals("taken: |", press(LONG));
    }

    void unlock(int user) {
        context.sendBroadcast(new Intent(Intent.ACTION_USER_UNLOCKED)
                .putExtra(Intent.EXTRA_USER_HANDLE, user));
        after(0);
        app.clearBroadcastIntents();
    }

    String launch() {
        return Settings.System.getString(context.getContentResolver(), "camera_launch");
    }

    @Test
    public void lineagesSwitchStartsOutOnAndStaysAsItWasLeft() {
        unlock(0);
        assertEquals("1", launch());
        set("camera_launch", 0);
        unlock(0);
        assertEquals("0", launch());
        Settings.System.putString(context.getContentResolver(), "camera_launch", null);
        assertEquals("nothing is filled in by a press", "taken: |click screenshot", press(SHORT));
        assertNull(launch());
        unlock(android.os.UserHandle.USER_NULL);
        assertNull("nobody in particular", launch());
        unlock(0);
        assertEquals("1", launch());
        assertEquals("taken: buzz camera|", press(LONG));
    }

    @Test
    public void aDarkScreenOpensTheCameraOnly() {
        light(false);
        assertEquals("taken: |", press(SHORT));
        assertEquals("taken: buzz camera|", press(LONG));
        set("camera_launch", 0);
        assertEquals("left: |", press(SHORT));
        assertEquals("left: |", press(LONG));
    }

    @Test
    public void lineageOptionsThatNeedThePressGetIt() {
        set("camera_wake_screen", 1);
        assertEquals("taken: |click screenshot", press(SHORT));
        light(false);
        press = SystemClock.uptimeMillis();
        assertFalse("a full press on a dark phone lights it", key(CAMERA, DOWN, 0, 0));
        after(LONG);
        assertFalse(up());
        assertEquals("", done());
        set("camera_sleep_on_release", 1);
        for (boolean lit : new boolean[] {true, false}) {
            light(lit);
            assertEquals("left: |", press(SHORT));
            light(lit);
            assertEquals("left: |", press(LONG));
        }
    }

    /** With "Wake device" on, the half press has already lit the phone when the full press comes. */
    @Test
    public void aPressThatLightsThePhoneTakesNoScreenshot() {
        set("camera_wake_screen", 1);
        light(false);
        assertEquals("taken: |", press(SHORT));
        assertEquals("lit before the press", "taken: |click screenshot", press(SHORT));
        light(false);
        assertEquals("taken: buzz camera|", press(LONG));
    }

    /** LineageOS greys "Screen peek" out without "Wake device", but keeps its last value. */
    @Test
    public void screenPeekAloneChangesNothing() {
        set("camera_sleep_on_release", 1);
        assertEquals("taken: |click screenshot", press(SHORT));
        assertEquals("taken: buzz camera|", press(LONG));
    }

    @Test
    public void nothingDuringSetUp() {
        Settings.Secure.putInt(context.getContentResolver(), Settings.Secure.USER_SETUP_COMPLETE, 0);
        assertEquals("left: |", press(SHORT));
        assertEquals("left: |", press(LONG));
    }

    @Test
    public void otherKeysAreNotTouched() {
        halfPress = press = SystemClock.uptimeMillis();
        for (int code : new int[] {FOCUS, KeyEvent.KEYCODE_VOLUME_UP,
                KeyEvent.KEYCODE_VOLUME_DOWN, KeyEvent.KEYCODE_POWER, KeyEvent.KEYCODE_HOME}) {
            assertFalse(key(code, DOWN, 0, 0));
            after(LONG);
            assertFalse(key(code, UP, 0, 0));
        }
        assertEquals("", done());
    }

    @Test
    public void theProcessorStaysAwakeOnlyForThePress() {
        light(false);
        down();
        PowerManager.WakeLock awake = ShadowPowerManager.getLatestWakeLock();
        assertTrue(awake.isHeld());
        up();
        assertFalse("let go with a quick release", awake.isHeld());
        down();
        after(LONG);
        assertTrue("still on while the camera starts", awake.isHeld());
        up();
        assertTrue(awake.isHeld());
    }

    @Test
    public void aPropertyKeepsAllOfItOut() {
        SystemProperties.set("persist.pdx256.camera_button.off", "1");
        int receivers = app.getRegisteredReceivers().size();
        int cameraCallbacks = callbacks();
        start();
        assertEquals("left: |", press(SHORT));
        assertEquals("left: |", press(LONG));
        assertEquals("nothing listens", receivers, app.getRegisteredReceivers().size());
        assertEquals("nothing listens", cameraCallbacks, callbacks());
        SystemProperties.set("persist.pdx256.camera_button.off", "0");
        start();
        assertEquals("taken: |click screenshot", press(SHORT));
        assertEquals("taken: buzz camera|", press(LONG));
    }

    int callbacks() {
        return ReflectionHelpers.<java.util.Collection<?>>getField(cameras, "registeredCallbacks").size();
    }

    /** With the fifth, Android goes into its rescue mode and in the end offers to erase the phone. */
    @Test
    public void theThirdStartInTenMinutesGoesWithoutIt() {
        assertEquals("taken: |click screenshot", press(SHORT));
        start();
        assertEquals("taken: |click screenshot", press(SHORT));
        for (long pause : new long[] {0, 0, TEN_MINUTES - 60_000}) {
            after(pause);
            start();
            assertEquals("left: |", press(SHORT));
            assertEquals("left: |", press(LONG));
        }
        after(TEN_MINUTES);
        start();
        assertEquals("taken: |click screenshot", press(SHORT));
        assertEquals("taken: buzz camera|", press(LONG));
    }

    /** Anything that goes wrong has to stay in here: this runs in Android's core process. */
    @Test
    public void troubleLeavesTheButtonToLineage() {
        class Broken extends ContextWrapper {
            Throwable trouble;

            Broken() {
                super(RuntimeEnvironment.getApplication());
            }

            private void fail() {
                if (trouble instanceof Error) throw (Error) trouble;
                if (trouble != null) throw (RuntimeException) trouble;
            }

            @Override
            public Context createContextAsUser(android.os.UserHandle user, int flags) {
                fail();
                return super.createContextAsUser(user, flags);
            }

            @Override
            public android.content.ContentResolver getContentResolver() {
                fail();
                return super.getContentResolver();
            }

            @Override
            public Object getSystemService(String name) {
                fail();
                return super.getSystemService(name);
            }

            @Override
            public void sendBroadcastAsUser(Intent intent, android.os.UserHandle user, String who) {
                fail();
                super.sendBroadcastAsUser(intent, user, who);
            }

            @Override
            public Intent registerReceiver(android.content.BroadcastReceiver receiver,
                    android.content.IntentFilter filter, int flags) {
                fail();
                return super.registerReceiver(receiver, filter, flags);
            }
        }
        for (Throwable trouble : new Throwable[] {
                new IllegalStateException("test"), new NoSuchMethodError("test"),
                new OutOfMemoryError("test")}) {
            after(TEN_MINUTES);
            Broken broken = new Broken();
            handler = new KeyHandler(broken);
            after(CHANGING);
            broken.trouble = trouble;
            unlock(0);
            assertEquals("left: |", press(SHORT));
            assertEquals("left: |", press(LONG));

            // Trouble only once the press is taken: no camera, no screenshot, no crash.
            broken.trouble = null;
            assertTrue(down());
            broken.trouble = trouble;
            after(LONG);
            assertTrue(up());
            broken.trouble = null;
            assertTrue(down());
            after(SHORT);
            broken.trouble = trouble;
            assertTrue(up());
            assertEquals("", done());

            broken.trouble = null;
            assertEquals("taken: |click screenshot", press(SHORT));
            assertEquals("taken: buzz camera|", press(LONG));
        }
    }

    @Test
    public void thePageSwitchesTheQuickPress() {
        for (boolean on : new boolean[] {false, true}) {
            try (var controller = Robolectric.buildActivity(ButtonActivity.class)) {
                Activity activity = controller.setup().get();
                assertEquals("Camera button", activity.getTitle().toString());
                Switch quick = quick(activity);
                assertEquals("on at first, then as it was left", !on, quick.isChecked());
                quick.performClick();
                assertEquals(on, quick.isChecked());
                controller.recreate();
                assertEquals(on, quick(controller.get()).isChecked());
            }
            assertEquals(on ? "taken: |click screenshot" : "taken: |", press(SHORT));
        }
    }

    static Switch quick(Activity activity) {
        ScrollView scroll = (ScrollView)
                ((ViewGroup) activity.findViewById(android.R.id.content)).getChildAt(0);
        return (Switch) ((LinearLayout) scroll.getChildAt(0)).getChildAt(0);
    }
}
