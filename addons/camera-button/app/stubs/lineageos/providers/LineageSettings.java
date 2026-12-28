package lineageos.providers;

import android.content.ContentResolver;
import android.provider.Settings;

/** Stand-in for LineageOS's own, to compile against. It is not packed. The tests use it too. */
public final class LineageSettings {
    public static final class System {
        public static final String CAMERA_LAUNCH = "camera_launch";
        public static final String CAMERA_WAKE_SCREEN = "camera_wake_screen";
        public static final String CAMERA_SLEEP_ON_RELEASE = "camera_sleep_on_release";

        public static int getIntForUser(ContentResolver resolver, String name, int preset, int user) {
            return Settings.System.getInt(resolver, name, preset);
        }

        public static String getStringForUser(ContentResolver resolver, String name, int user) {
            return Settings.System.getString(resolver, name);
        }

        public static boolean putIntForUser(ContentResolver resolver, String name, int value, int user) {
            return Settings.System.putInt(resolver, name, value);
        }
    }
}
