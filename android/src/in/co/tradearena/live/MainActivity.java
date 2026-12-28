package in.co.tradearena.live;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

/** One plain screen: connected or not, and what is left to allow. */
public class MainActivity extends Activity {
    private final Handler main = new Handler(Looper.getMainLooper());
    private TextView words;
    private Button forget;
    private final Runnable tick =
            new Runnable() {
                @Override
                public void run() {
                    draw();
                    main.postDelayed(this, 1_000);
                }
            };

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        int pad = Math.round(24 * getResources().getDisplayMetrics().density);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(pad, pad, pad, pad);
        words = new TextView(this);
        words.setTextSize(18);
        words.setPadding(0, 0, 0, pad);
        box.addView(words);
        box.addView(
                button(
                        "Notification settings",
                        v ->
                                startActivity(
                                        new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                                                .putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName()))));
        box.addView(
                button(
                        "Battery settings (choose: don't optimise)",
                        v ->
                                startActivity(
                                        new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))));
        forget =
                button(
                        "Disconnect this phone",
                        v -> {
                            Store.forget(this);
                            stopService(new Intent(this, LiveService.class));
                            draw();
                        });
        box.addView(forget);
        setContentView(box);
        if (Build.VERSION.SDK_INT >= 33)
            requestPermissions(new String[] {"android.permission.POST_NOTIFICATIONS"}, 1);
        if (b == null) link(getIntent());
        LiveService.start(this);
    }

    private Button button(String text, View.OnClickListener f) {
        Button x = new Button(this);
        x.setText(text);
        x.setAllCaps(false);
        x.setOnClickListener(f);
        return x;
    }

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        link(i);
    }

    /** tradearena-live://pair?u=feed&t=key, from the button in TradeArena. Asked, never assumed:
     * any web page could open such a link. */
    private void link(Intent i) {
        Uri d = i == null ? null : i.getData();
        if (d == null || !"tradearena-live".equals(d.getScheme())) return;
        String url = d.getQueryParameter("u");
        String token = d.getQueryParameter("t");
        if (url == null || token == null || !url.startsWith("https://")) return;
        new AlertDialog.Builder(this)
                .setTitle("Show the P&L of " + Uri.parse(url).getAuthority() + "?")
                .setMessage("This phone will be able to read your open P&L, nothing else.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton(
                        "Connect",
                        (x, w) -> {
                            Store.pair(this, url, token);
                            LiveService.start(this);
                            draw();
                        })
                .show();
    }

    private void draw() {
        boolean on = Store.token(this) != null;
        words.setText(
                on
                        ? LiveService.status
                        : "Not connected.\n\nOpen TradeArena on this phone, go to Settings > Alerts > Live P&L app and tap Connect this phone.");
        forget.setVisibility(on ? View.VISIBLE : View.GONE);
    }

    @Override
    protected void onResume() {
        super.onResume();
        main.post(tick);
    }

    @Override
    protected void onPause() {
        main.removeCallbacks(tick);
        super.onPause();
    }
}
