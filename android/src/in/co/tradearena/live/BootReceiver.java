package in.co.tradearena.live;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** Live again after a restart of the phone or an update of the app. */
public class BootReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context c, Intent i) {
        String a = i.getAction();
        if (Intent.ACTION_BOOT_COMPLETED.equals(a) || Intent.ACTION_MY_PACKAGE_REPLACED.equals(a))
            LiveService.start(c);
    }
}
