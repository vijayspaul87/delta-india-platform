package in.co.tradearena.live;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.widget.RemoteViews;

/** The same P&L as a widget (home screen; the lock screen on phones that allow widgets there). */
public class PnlWidget extends AppWidgetProvider {
    @Override
    public void onUpdate(Context c, AppWidgetManager m, int[] ids) {
        draw(c, Store.token(c) == null ? c.getString(R.string.app) + "\nnot connected" : "\u2026");
    }

    static void draw(Context c, CharSequence words) {
        AppWidgetManager m = AppWidgetManager.getInstance(c);
        ComponentName me = new ComponentName(c, PnlWidget.class);
        if (m == null || m.getAppWidgetIds(me).length == 0) return;
        RemoteViews v = new RemoteViews(c.getPackageName(), R.layout.widget);
        v.setTextViewText(R.id.text, words);
        v.setOnClickPendingIntent(
                R.id.box,
                PendingIntent.getActivity(
                        c, 1, new Intent(c, MainActivity.class), PendingIntent.FLAG_IMMUTABLE));
        m.updateAppWidget(me, v);
    }
}
