package in.co.tradearena.live;

import android.graphics.Typeface;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.ForegroundColorSpan;
import android.text.style.StyleSpan;
import java.util.Locale;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** One message of the feed: each open symbol and its P&L after fees, green or red. */
final class Pnl {
    static final int GREEN = 0xFF1FB567;
    static final int RED = 0xFFF0474F;

    final String[] names;
    final double[] nets;

    private Pnl(String[] names, double[] nets) {
        this.names = names;
        this.nets = nets;
    }

    static Pnl parse(String line) throws JSONException {
        JSONArray rows = new JSONObject(line).getJSONArray("rows");
        String[] n = new String[rows.length()];
        double[] p = new double[rows.length()];
        for (int i = 0; i < n.length; i++) {
            n[i] = rows.getJSONObject(i).getString("n");
            p[i] = rows.getJSONObject(i).getDouble("p");
        }
        return new Pnl(n, p);
    }

    boolean flat() {
        return names.length == 0;
    }

    static String usd(double v) {
        return String.format(Locale.US, "%s$%,.2f", v >= 0 ? "+" : "\u2212", Math.abs(v));
    }

    CharSequence text(String between) {
        SpannableStringBuilder b = new SpannableStringBuilder();
        for (int i = 0; i < names.length; i++) {
            if (i > 0) b.append(between);
            int from = b.length();
            // the name too: a phone's own text colour can be unreadable on its lock screen
            b.append(names[i]).append(' ').append(usd(nets[i]));
            int color = nets[i] >= 0 ? GREEN : RED;
            b.setSpan(new ForegroundColorSpan(color), from, b.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            b.setSpan(new StyleSpan(Typeface.BOLD), from, b.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        }
        return b;
    }
}
