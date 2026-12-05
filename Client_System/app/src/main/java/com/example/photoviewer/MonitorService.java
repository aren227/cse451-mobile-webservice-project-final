package com.example.photoviewer;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.os.Build;
import android.os.IBinder;
import android.util.Log;

import androidx.core.app.NotificationCompat;
import androidx.core.app.TaskStackBuilder;
import androidx.core.content.ContextCompat;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.IOException;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

/**
 * 5. 새 목격 알림 (중간 프로젝트 감시 모드 재사용). 진행 중인 수색이 있는 동안 10초마다
 * GET /api/alerts/?since_id= 를 폴링해 목격 사진이 들어간 알림(BigPictureStyle)을 띄운다.
 * 알림을 누르면 해당 수색의 후보 목록으로 이동. 진행 중인 수색이 없으면 스스로 종료.
 */
public class MonitorService extends Service {
    private static final String TAG = "MonitorService";
    private static final String CHANNEL_MONITOR = "monitor";      // 알림 대기 중 상태 표시 (조용히)
    private static final String CHANNEL_ALERT = "sighting_alert"; // 새 목격 알림 (소리·헤드업)
    private static final int ID_MONITOR = 1;
    private static final long INTERVAL_SEC = 10;
    private static final int FIRST_MAX = 3;  // 로그인 직후 첫 폴링에서 띄울 최대 알림 수

    private ScheduledExecutorService scheduler;
    private SharedPreferences prefs;

    static void start(Context c) {
        try {
            ContextCompat.startForegroundService(c, new Intent(c, MonitorService.class));
        } catch (RuntimeException e) {  // 백그라운드에서는 포그라운드 서비스를 시작할 수 없음 (Android 12+)
            Log.w(TAG, "start failed", e);
        }
    }

    static void stop(Context c) {
        c.stopService(new Intent(c, MonitorService.class));
    }

    @Override
    public void onCreate() {
        super.onCreate();
        prefs = ApiClient.prefs(this);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationManager nm = getSystemService(NotificationManager.class);
            nm.createNotificationChannel(new NotificationChannel(CHANNEL_MONITOR, "수색 알림 대기", NotificationManager.IMPORTANCE_LOW));
            nm.createNotificationChannel(new NotificationChannel(CHANNEL_ALERT, "새 목격 알림", NotificationManager.IMPORTANCE_HIGH));
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        Notification ongoing = ongoing("진행 중인 수색의 새 목격을 " + INTERVAL_SEC + "초마다 확인합니다");
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(ID_MONITOR, ongoing, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        } else {
            startForeground(ID_MONITOR, ongoing);
        }
        if (scheduler == null) {
            scheduler = Executors.newSingleThreadScheduledExecutor();
            scheduler.scheduleWithFixedDelay(this::poll, 0, INTERVAL_SEC, TimeUnit.SECONDS);
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        if (scheduler != null) {
            scheduler.shutdownNow();
        }
        super.onDestroy();
    }

    // Android 15+: dataSync 포그라운드 서비스는 하루 실행 시간 제한이 있어, 제한에 걸리면 스스로 종료해야 함
    @Override
    public void onTimeout(int startId, int fgsType) {
        stopSelf();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private Notification ongoing(String text) {
        Intent open = new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        return new NotificationCompat.Builder(this, CHANNEL_MONITOR)
                .setSmallIcon(android.R.drawable.ic_menu_search)
                .setContentTitle("실종자 수색 — 새 목격 알림 대기 중")
                .setContentText(text)
                .setContentIntent(PendingIntent.getActivity(this, 0, open, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE))
                .setOngoing(true)
                .build();
    }

    private void poll() {
        if (!ApiClient.loggedIn(this)) {
            stopSelf();
            return;
        }
        try {
            int active = ApiClient.getObject(this, "/api/cases/?status=active&page_size=1").optInt("count");
            if (active == 0) {  // 진행 중인 수색이 없으면 폴링할 필요 없음
                stopSelf();
                return;
            }
            getSystemService(NotificationManager.class).notify(ID_MONITOR,
                    ongoing("진행 중인 수색 " + active + "건 · " + INTERVAL_SEC + "초마다 새 목격 확인"));
            // 커서(마지막 알림 id)가 없으면 since_id=0 → 최근 FIRST_MAX건 중 안 본 것만 표시, 그 뒤로는 마지막 id 이후만
            boolean first = !prefs.contains("last_alert_id");
            long since = prefs.getLong("last_alert_id", 0);
            JSONArray alerts = ApiClient.getArray(this, "/api/alerts/?since_id=" + since);
            for (int i = 0; i < alerts.length(); i++) {
                JSONObject a = alerts.getJSONObject(i);
                if (!a.optBoolean("seen") && (!first || i >= alerts.length() - FIRST_MAX)) {
                    notifyAlert(a);
                }
                since = Math.max(since, a.optLong("id"));
            }
            prefs.edit().putLong("last_alert_id", since).apply();
        } catch (ApiClient.ApiException e) {
            Log.w(TAG, "poll failed: " + e.code, e);
            if (e.code == 401 || e.code == 403) {
                stopSelf();
            }
        } catch (Exception e) {
            Log.w(TAG, "poll failed", e);
        }
    }

    private void notifyAlert(JSONObject a) {
        int alertId = a.optInt("id");
        int caseId = a.optInt("case_id");
        JSONObject s = a.optJSONObject("sighting");
        JSONObject cam = s == null ? null : s.optJSONObject("camera");
        Bitmap crop = null, frame = null;
        try {  // 크롭은 큰 아이콘, 전체 프레임은 펼친 사진
            if (ApiClient.has(s, "image_url")) {
                crop = ApiClient.loadBitmap(this, s.getString("image_url"), 256);
            }
            if (ApiClient.has(s, "frame_image_url")) {
                frame = ApiClient.loadBitmap(this, s.getString("frame_image_url"), 640);
            }
        } catch (IOException | org.json.JSONException e) {
            Log.w(TAG, "image download failed", e);
        }
        String text = (cam == null ? "-" : cam.optString("name")) + " · " + Ui.time(ApiClient.str(s, "t_best"))
                + " · 점수 " + Ui.pct(a.optDouble("score"));
        // 누르면: 그 수색의 후보 목록 / 뒤로 가기는 수색 목록
        Intent open = new Intent(this, CandidatesActivity.class)
                .putExtra(CandidatesActivity.EXTRA_CASE_ID, caseId)
                .putExtra(CandidatesActivity.EXTRA_ALERT_ID, alertId);
        PendingIntent pi = TaskStackBuilder.create(this)
                .addNextIntentWithParentStack(open)
                .getPendingIntent(alertId, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        NotificationCompat.Builder b = new NotificationCompat.Builder(this, CHANNEL_ALERT)
                .setSmallIcon(android.R.drawable.ic_dialog_alert)
                .setContentTitle("새 목격: " + a.optString("case_title"))
                .setContentText(text)
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setCategory(NotificationCompat.CATEGORY_ALARM)
                .setContentIntent(pi)
                .setAutoCancel(true);
        if (crop != null) {
            b.setLargeIcon(crop);
        }
        if (frame != null) {
            b.setStyle(new NotificationCompat.BigPictureStyle().bigPicture(frame).setSummaryText(text));
        }
        getSystemService(NotificationManager.class).notify(1000 + alertId, b.build());
    }
}
