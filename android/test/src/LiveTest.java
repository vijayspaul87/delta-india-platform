package in.co.tradearena.live;

import static org.junit.Assert.*;
import static org.robolectric.Shadows.shadowOf;

import android.app.AlertDialog;
import android.app.Notification;
import android.app.NotificationManager;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.net.Uri;
import android.os.Looper;
import android.text.Spanned;
import android.text.style.ForegroundColorSpan;
import android.view.View;
import android.widget.FrameLayout;
import com.sun.net.httpserver.HttpServer;
import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.Executors;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.BooleanSupplier;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.android.controller.ActivityController;
import org.robolectric.android.controller.ServiceController;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.GraphicsMode;
import org.robolectric.shadows.ShadowAlertDialog;

/** The app against a real HTTP feed on this machine. */
@RunWith(RobolectricTestRunner.class)
@Config(sdk = 34)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
public class LiveTest {
    static final String TWO = "{\"rows\":[{\"n\":\"BTC\",\"p\":1241.5},{\"n\":\"Gold\",\"p\":-3.1}],\"total\":1238.4}";

    final Context c = RuntimeEnvironment.getApplication();
    final BlockingQueue<String> lines = new LinkedBlockingQueue<>();
    final AtomicInteger calls = new AtomicInteger();
    HttpServer server;
    ServiceController<LiveService> svc;
    volatile String auth;

    @Before
    public void up() throws Exception {
        server = HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
        server.setExecutor(Executors.newCachedThreadPool());
        server.createContext(
                "/pnl",
                x -> {
                    calls.incrementAndGet();
                    auth = x.getRequestHeaders().getFirst("Authorization");
                    if (!"Bearer good".equals(auth)) {
                        x.sendResponseHeaders(401, -1);
                        return;
                    }
                    x.sendResponseHeaders(200, 0);
                    try (OutputStream o = x.getResponseBody()) {
                        while (true) {
                            o.write((lines.take() + "\n").getBytes(StandardCharsets.UTF_8));
                            o.flush();
                        }
                    } catch (InterruptedException e) {
                        Thread.currentThread().interrupt();
                    }
                });
        server.start();
    }

    @After
    public void down() {
        if (svc != null) svc.destroy();
        server.stop(0);
    }

    void run(String key) {
        Store.pair(c, "http://127.0.0.1:" + server.getAddress().getPort() + "/pnl", key);
        svc = Robolectric.buildService(LiveService.class).create().startCommand(0, 1);
    }

    Notification live() {
        return shadowOf(c.getSystemService(NotificationManager.class)).getNotification(LiveService.LIVE_ID);
    }

    void until(String what, BooleanSupplier ok) throws Exception {
        for (int i = 0; i < 200; i++) {
            shadowOf(Looper.getMainLooper()).idle();
            if (ok.getAsBoolean()) return;
            Thread.sleep(20);
        }
        fail(what + "; status: " + LiveService.status);
    }

    static String title(Notification n) {
        return n.extras.getCharSequence(Notification.EXTRA_TITLE).toString();
    }

    @Test
    public void showsEachSymbolGreenOrRedAndFollows() throws Exception {
        run("good");
        lines.add(TWO);
        until("no P&L", () -> live() != null);
        assertEquals("Bearer good", auth);
        Notification n = live();
        assertEquals("BTC +$1,241.50   Gold \u2212$3.10", title(n));
        Spanned s = (Spanned) n.extras.getCharSequence(Notification.EXTRA_TITLE);
        ForegroundColorSpan[] k = s.getSpans(0, s.length(), ForegroundColorSpan.class);
        assertEquals(Pnl.GREEN, k[0].getForegroundColor());
        assertEquals(Pnl.RED, k[1].getForegroundColor());
        assertEquals(Notification.VISIBILITY_PUBLIC, n.visibility);
        assertTrue((n.flags & Notification.FLAG_ONGOING_EVENT) != 0);
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        assertEquals(NotificationManager.IMPORTANCE_DEFAULT, nm.getNotificationChannel(LiveService.LIVE).getImportance());
        assertNull(nm.getNotificationChannel(LiveService.LIVE).getSound());
        draw(n);

        lines.add("{\"rows\":[{\"n\":\"BTC\",\"p\":-2}],\"total\":-2}");
        until("did not follow", () -> title(live()).equals("BTC \u2212$2.00"));
        lines.add("{\"rows\":[],\"total\":0}");
        until("still there when flat", () -> live() == null);
    }

    @Test
    public void anOldNumberIsTakenAway() throws Exception {
        run("good");
        lines.add(TWO);
        until("no P&L", () -> live() != null);
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(16));
        assertNull(live());
    }

    @Test
    public void closesWithTheScreenOffAndIsBackWhenItComesOn() throws Exception {
        run("good");
        lines.add(TWO);
        until("no P&L", () -> live() != null);
        c.sendBroadcast(new Intent(Intent.ACTION_SCREEN_OFF));
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(31));
        assertNull(live());
        int before = calls.get();
        c.sendBroadcast(new Intent(Intent.ACTION_SCREEN_ON));
        until("did not connect again", () -> calls.get() > before);
        for (int i = 0; i < 3; i++) lines.add(TWO); // the closed line may still take one
        until("not back", () -> live() != null);
    }

    @Test
    public void aRemovedPhoneStops() throws Exception {
        run("bad");
        until("kept going", () -> LiveService.status.startsWith("This phone was removed"));
        shadowOf(Looper.getMainLooper()).idle();
        assertTrue(shadowOf(svc.get()).isStoppedBySelf());
        assertNull(live());
        assertEquals(1, calls.get());
    }

    @Test
    public void aLinkConnectsOnlyAfterYes() {
        Uri u = Uri.parse("tradearena-live://pair?u=https%3A%2F%2Fa.example%2Fpnl&t=k");
        ActivityController<MainActivity> a =
                Robolectric.buildActivity(MainActivity.class, new Intent(Intent.ACTION_VIEW, u)).setup();
        assertNull(Store.token(c));
        AlertDialog d = (AlertDialog) ShadowAlertDialog.getLatestDialog();
        assertTrue(shadowOf(d).getTitle().toString().contains("a.example"));
        d.getButton(DialogInterface.BUTTON_POSITIVE).performClick();
        shadowOf(Looper.getMainLooper()).idle();
        assertEquals("k", Store.token(c));
        assertEquals("https://a.example/pnl", Store.url(c));
        a.get().onNewIntent(new Intent(Intent.ACTION_VIEW, Uri.parse("tradearena-live://pair?u=http%3A%2F%2Fa&t=z")));
        assertEquals("k", Store.token(c)); // plain http is ignored
    }

    /** A picture of the line and of the widget, for a person to look at. */
    void draw(Notification n) throws Exception {
        String dir = System.getenv("SHOTS");
        if (dir == null) return;
        c.setTheme(android.R.style.Theme_DeviceDefault);
        FrameLayout f = new FrameLayout(c);
        f.setBackgroundColor(0xFF23262B);
        f.setPadding(40, 30, 40, 30);
        f.addView(n.contentView.apply(c, f));
        save(f, 1000, dir + "/line.png");
        FrameLayout w = new FrameLayout(c);
        android.widget.RemoteViews v = new android.widget.RemoteViews(c.getPackageName(), R.layout.widget);
        v.setTextViewText(R.id.text, Pnl.parse(TWO).text("\n"));
        w.addView(v.apply(c, w));
        save(w, 500, dir + "/widget.png");
    }

    static void save(View v, int width, String to) throws Exception {
        v.measure(View.MeasureSpec.makeMeasureSpec(width, View.MeasureSpec.EXACTLY), 0);
        v.layout(0, 0, width, v.getMeasuredHeight());
        Bitmap b = Bitmap.createBitmap(width, v.getMeasuredHeight(), Bitmap.Config.ARGB_8888);
        v.draw(new Canvas(b));
        try (FileOutputStream o = new FileOutputStream(new File(to))) {
            b.compress(Bitmap.CompressFormat.PNG, 100, o);
        }
    }
}
