package in.co.tradearena.live;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ServiceInfo;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.widget.RemoteViews;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import org.json.JSONException;

/**
 * Keeps one line open to the server while the screen is on and shows each update at once.
 *
 * <p>Two notifications: the quiet one Android demands of a running service (hidden on the lock
 * screen), and the P&L itself, there only while a position is open. The P&L is put up anew each
 * time the screen comes on, because some phones keep only new notifications on the lock screen.
 * With the screen off the line is closed (battery). A number older than STALE_MS is never shown.
 */
public class LiveService extends Service {
    static final String QUIET = "quiet";
    static final String LIVE = "live";
    static final int QUIET_ID = 1;
    static final int LIVE_ID = 2;
    static final long STALE_MS = 12_000;
    static final long OFF_MS = 30_000;

    /** What the app's own screen says about the connection. */
    static volatile String status = "Not running";

    private final Handler main = new Handler(Looper.getMainLooper());
    private Thread reader;
    private volatile boolean want;
    private volatile HttpURLConnection line;
    private Pnl last;
    private long lastAt;

    private final BroadcastReceiver screen =
            new BroadcastReceiver() {
                @Override
                public void onReceive(Context c, Intent i) {
                    if (Intent.ACTION_SCREEN_ON.equals(i.getAction())) screenOn();
                    else main.postDelayed(off, OFF_MS);
                }
            };

    private final Runnable off = this::disconnect;
    private final Runnable check =
            new Runnable() {
                @Override
                public void run() {
                    show();
                    main.postDelayed(this, 3_000);
                }
            };

    static void start(Context c) {
        if (Store.token(c) != null) c.startForegroundService(new Intent(c, LiveService.class));
    }

    @Override
    public void onCreate() {
        super.onCreate();
        NotificationManager nm = getSystemService(NotificationManager.class);
        NotificationChannel q =
                new NotificationChannel(QUIET, "Running", NotificationManager.IMPORTANCE_MIN);
        q.setLockscreenVisibility(Notification.VISIBILITY_SECRET);
        nm.createNotificationChannel(q);
        // normal importance (phones hide "silent" ones on the lock screen), but without a sound
        NotificationChannel l =
                new NotificationChannel(LIVE, "Live P&L", NotificationManager.IMPORTANCE_DEFAULT);
        l.setSound(null, null);
        l.enableVibration(false);
        l.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC);
        nm.createNotificationChannel(l);
        IntentFilter f = new IntentFilter(Intent.ACTION_SCREEN_ON);
        f.addAction(Intent.ACTION_SCREEN_OFF);
        registerReceiver(screen, f);
    }

    @Override
    public int onStartCommand(Intent i, int flags, int id) {
        Notification n =
                new Notification.Builder(this, QUIET)
                        .setSmallIcon(R.drawable.ic_note)
                        .setContentTitle(getString(R.string.app))
                        .setContentText("Shows your P&L while a trade is open")
                        .setVisibility(Notification.VISIBILITY_SECRET)
                        .setContentIntent(open())
                        .build();
        if (Build.VERSION.SDK_INT >= 34)
            startForeground(QUIET_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        else startForeground(QUIET_ID, n);
        if (Store.token(this) == null) {
            stopSelf();
            return START_NOT_STICKY;
        }
        disconnect(); // paired again: the new key
        if (getSystemService(PowerManager.class).isInteractive()) screenOn();
        return START_STICKY;
    }

    private void screenOn() {
        main.removeCallbacks(off);
        getSystemService(NotificationManager.class).cancel(LIVE_ID);
        if (last != null && SystemClock.elapsedRealtime() - lastAt > 3_000) {
            // the line may have died while the phone slept: do not wait to find out
            disconnect();
        }
        connect();
        main.removeCallbacks(check);
        main.post(check);
    }

    private void connect() {
        if (want) return;
        want = true;
        status = "Connecting";
        Thread t = new Thread(this::read, "feed");
        reader = t;
        t.start();
    }

    private void disconnect() {
        want = false;
        Thread t = reader;
        reader = null;
        HttpURLConnection c = line;
        line = null;
        if (t != null) t.interrupt();
        if (c != null) new Thread(c::disconnect).start(); // closing a socket is network too
        main.removeCallbacks(check);
        last = null;
        show();
    }

    private boolean mine() {
        return want && reader == Thread.currentThread();
    }

    private void read() {
        long wait = 1_000;
        while (mine()) {
            HttpURLConnection c = null;
            try {
                c = (HttpURLConnection) new URL(Store.url(this)).openConnection();
                line = c;
                c.setConnectTimeout(10_000);
                c.setReadTimeout(15_000);
                c.setInstanceFollowRedirects(false); // a login page is not the feed
                c.setRequestProperty("Authorization", "Bearer " + Store.token(this));
                c.setRequestProperty("Accept", "text/event-stream");
                c.setRequestProperty("Accept-Encoding", "identity");
                int code = c.getResponseCode();
                if (code == 401) {
                    status = "This phone was removed: connect it again in TradeArena, Settings > Alerts";
                    main.post(this::stopSelf);
                    return;
                }
                if (code >= 300 && code < 400)
                    status = "Cloudflare asks for a login on this path: see the setup steps in Settings > Alerts";
                else if (code != 200) status = "The server answered " + code;
                else {
                    BufferedReader r =
                            new BufferedReader(
                                    new InputStreamReader(c.getInputStream(), StandardCharsets.UTF_8));
                    String s;
                    while (mine() && (s = r.readLine()) != null) {
                        if (s.isEmpty()) continue;
                        Pnl p = Pnl.parse(s);
                        wait = 1_000;
                        Thread me = Thread.currentThread();
                        main.post(
                                () -> {
                                    if (reader != me) return;
                                    last = p;
                                    lastAt = SystemClock.elapsedRealtime();
                                    status = p.flat() ? "Connected. No open trade" : "Connected, live";
                                    show();
                                });
                    }
                }
            } catch (IOException | JSONException e) {
                if (mine()) status = "No connection, trying again";
            } finally {
                if (c != null) c.disconnect();
            }
            if (!mine()) return;
            SystemClock.sleep(wait);
            wait = Math.min(wait * 2, 30_000);
        }
    }

    private PendingIntent open() {
        Intent i = new Intent(this, MainActivity.class);
        String url = Store.url(this);
        if (url != null) {
            Uri u = Uri.parse(url);
            i = new Intent(Intent.ACTION_VIEW, Uri.parse("https://" + u.getAuthority() + "/app/positions"));
        }
        return PendingIntent.getActivity(
                this, 0, i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    private void show() {
        NotificationManager nm = getSystemService(NotificationManager.class);
        boolean fresh = last != null && SystemClock.elapsedRealtime() - lastAt < STALE_MS;
        if (!fresh || last.flat()) nm.cancel(LIVE_ID);
        else nm.notify(LIVE_ID, note(this, last, open()));
        PnlWidget.draw(this, !fresh ? "\u2026" : last.flat() ? "No open trade" : last.text("\n"));
    }

    static Notification note(Context c, Pnl p, PendingIntent open) {
        CharSequence words = p.text("   ");
        RemoteViews v = new RemoteViews(c.getPackageName(), R.layout.line);
        v.setTextViewText(R.id.text, words);
        return new Notification.Builder(c, LIVE)
                .setSmallIcon(R.drawable.ic_note)
                .setContentTitle(words)
                .setCustomContentView(v)
                .setStyle(new Notification.DecoratedCustomViewStyle())
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .setCategory(Notification.CATEGORY_STATUS)
                .setOnlyAlertOnce(true)
                .setOngoing(true)
                .setShowWhen(false)
                .setContentIntent(open)
                .build();
    }

    @Override
    public void onDestroy() {
        unregisterReceiver(screen);
        main.removeCallbacksAndMessages(null);
        disconnect();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent i) {
        return null;
    }
}
