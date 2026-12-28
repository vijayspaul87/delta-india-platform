package in.co.tradearena.live;

import android.content.Context;
import android.content.SharedPreferences;

/** The paired server and this phone's read-only key, private to the app. */
final class Store {
    private Store() {}

    private static SharedPreferences p(Context c) {
        return c.getSharedPreferences("live", Context.MODE_PRIVATE);
    }

    static void pair(Context c, String url, String token) {
        p(c).edit().putString("url", url).putString("token", token).apply();
    }

    static void forget(Context c) {
        p(c).edit().clear().apply();
    }

    static String url(Context c) {
        return p(c).getString("url", null);
    }

    static String token(Context c) {
        return p(c).getString("token", null);
    }
}
