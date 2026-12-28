// SPDX-License-Identifier: GPL-2.0-only
package org.pdx256.modemswitch;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.graphics.drawable.Icon;

/**
 * The notification for the time without emergency calls. The add-on calls this
 * after every change. It shows on the lock screen too, and its button works there,
 * for whoever has the phone in an emergency.
 */
public class Notice extends BroadcastReceiver {
    static final String SWITCH_ON = "org.pdx256.modemswitch.SWITCH_ON";
    private static final String CHANNEL = "off";
    private static final int ID = 1;

    @Override
    public void onReceive(Context context, Intent intent) {
        Link.prepare(context);
        if (SWITCH_ON.equals(intent.getAction())) {
            Link.ask(context, true);
            return;
        }
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        State state = State.of(Link.read(context));
        switch (state) {
            case OFF:
                manager.notify(ID, notice(context, manager, state, R.string.notice_off));
                break;
            case FAILED:
                manager.notify(ID, notice(context, manager, state, R.string.notice_failed));
                break;
            case SWITCHING_ON:
                manager.notify(ID, notice(context, manager, state, R.string.notice_switching));
                break;
            default:
                manager.cancel(ID);
        }
    }

    private static Notification notice(
            Context context, NotificationManager manager, State state, int about) {
        // Android keeps silent ones off the lock screen, so it is a normal one without a sound.
        NotificationChannel channel = new NotificationChannel(CHANNEL,
                context.getString(R.string.notice_channel), NotificationManager.IMPORTANCE_DEFAULT);
        channel.setSound(null, null);
        channel.setShowBadge(false);
        manager.createNotificationChannel(channel);

        String text = context.getString(about);
        Notification.Builder notice = new Notification.Builder(context, CHANNEL)
                .setSmallIcon(state.icon)
                .setContentTitle(context.getString(R.string.notice_title))
                .setContentText(text)
                .setStyle(new Notification.BigTextStyle().bigText(text))
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .setOngoing(true)
                .setShowWhen(false)
                .setLocalOnly(true)
                .setContentIntent(ModemActivity.open(context));
        if (state != State.SWITCHING_ON) {
            PendingIntent on = PendingIntent.getBroadcast(context, 0,
                    new Intent(context, Notice.class).setAction(SWITCH_ON), PendingIntent.FLAG_IMMUTABLE);
            notice.addAction(new Notification.Action.Builder(
                    Icon.createWithResource(context, R.drawable.ic_modem),
                    context.getString(R.string.notice_switch_on), on).build());
        }
        return notice.build();
    }
}
