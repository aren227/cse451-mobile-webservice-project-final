package com.example.photoviewer;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.util.LruCache;
import android.widget.ImageView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Iterator;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * 서버 주소·토큰 저장(SharedPreferences), HttpURLConnection + org.json 요청, 이미지 내려받기를 모은 공용 클래스.
 * 화면마다 같은 HTTP 코드를 반복하지 않도록 여기서만 서버와 통신한다.
 */
final class ApiClient {
    private static final String TAG = "ApiClient";
    static final String PREFS = "app";
    static final String LOCAL_URL = "http://10.0.2.2:8000";               // 에뮬레이터 → PC의 로컬 Django
    static final String PA_URL = "https://mathdong01.pythonanywhere.com";  // PythonAnywhere 배포 서버

    static final ExecutorService EXEC = Executors.newFixedThreadPool(4);  // API 요청·이미지 내려받기 공용
    static final Handler MAIN = new Handler(Looper.getMainLooper());

    // 이미지 메모리 캐시 (앱 최대 메모리의 1/8)
    private static final LruCache<String, Bitmap> CACHE =
            new LruCache<String, Bitmap>((int) Math.min(Runtime.getRuntime().maxMemory() / 8, Integer.MAX_VALUE)) {
                @Override
                protected int sizeOf(String key, Bitmap value) {
                    return value.getByteCount();
                }
            };

    private ApiClient() {
    }

    /** HTTP 에러: code = 응답 코드, message = 서버의 detail 또는 필드별 에러 */
    static class ApiException extends IOException {
        final int code;

        ApiException(int code, String message) {
            super(message);
            this.code = code;
        }
    }

    interface Work<T> {
        T run() throws Exception;
    }

    interface Done<T> {
        void done(T result);
    }

    // ---------------------------------------------------------------- 설정

    static SharedPreferences prefs(Context c) {
        return c.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    static String serverUrl(Context c) {
        return trimSlash(prefs(c).getString("server_url", LOCAL_URL));
    }

    static String token(Context c) {
        return prefs(c).getString("token", null);
    }

    static String username(Context c) {
        return prefs(c).getString("username", "");
    }

    static boolean loggedIn(Context c) {
        return token(c) != null;
    }

    static void saveLogin(Context c, String server, String token, String username, String role) {
        prefs(c).edit()
                .putString("server_url", trimSlash(server))
                .putString("token", token)
                .putString("username", username)
                .putString("role", role)
                .remove("last_alert_id")  // 서버·계정이 바뀌면 알림 기준도 다시
                .apply();
        Vocab.clear();  // 서버가 바뀌었을 수 있으므로 어휘도 다시 받음
    }

    static void logout(Context c) {
        prefs(c).edit().remove("token").remove("last_alert_id").apply();
    }

    static String trimSlash(String u) {
        u = u == null ? "" : u.trim();
        while (u.endsWith("/")) {
            u = u.substring(0, u.length() - 1);
        }
        return u;
    }

    /** "/api/..." 경로면 서버 주소를 붙이고, 이미 절대 주소(페이지네이션 next, 이미지 등)면 그대로 */
    static String url(Context c, String pathOrUrl) {
        if (pathOrUrl.startsWith("http://") || pathOrUrl.startsWith("https://")) {
            // 프록시 뒤 서버(PA)가 http로 주소를 만들어도 로그인한 서버가 https면 https로 요청
            if (pathOrUrl.startsWith("http://") && serverUrl(c).startsWith("https://") && ourServer(c, pathOrUrl)) {
                return "https://" + pathOrUrl.substring("http://".length());
            }
            return pathOrUrl;
        }
        return serverUrl(c) + pathOrUrl;
    }

    /** 로그인한 서버와 같은 호스트인지 (토큰은 우리 서버에만 보냄) */
    static boolean ourServer(Context c, String fullUrl) {
        String host = Uri.parse(fullUrl).getAuthority();
        return host != null && host.equals(Uri.parse(serverUrl(c)).getAuthority());
    }

    // ---------------------------------------------------------------- HTTP

    /** JSON 요청 한 번. body가 있으면 JSON으로 보냄. 4xx/5xx는 ApiException */
    static String send(String fullUrl, String method, JSONObject body, String token) throws IOException {
        HttpURLConnection conn = (HttpURLConnection) new URL(fullUrl).openConnection();
        try {
            conn.setRequestMethod(method);
            conn.setConnectTimeout(5000);
            conn.setReadTimeout(20000);  // 클라우드 서버는 한동안 요청이 없으면 첫 응답이 느림
            conn.setRequestProperty("Accept", "application/json");
            if (token != null) {
                conn.setRequestProperty("Authorization", "Token " + token);
            }
            if (body != null) {
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                try (OutputStream out = conn.getOutputStream()) {
                    out.write(body.toString().getBytes(StandardCharsets.UTF_8));
                }
            }
            int code = conn.getResponseCode();
            InputStream is = code < 400 ? conn.getInputStream() : conn.getErrorStream();
            String text = is == null ? "" : new String(readAll(is), StandardCharsets.UTF_8);
            if (code >= 400) {
                throw new ApiException(code, errorText(code, text));
            }
            return text;
        } finally {
            conn.disconnect();
        }
    }

    static String request(Context c, String method, String path, JSONObject body) throws IOException {
        String u = url(c, path);
        return send(u, method, body, ourServer(c, u) ? token(c) : null);
    }

    static JSONObject getObject(Context c, String path) throws IOException, JSONException {
        return new JSONObject(request(c, "GET", path, null));
    }

    static JSONArray getArray(Context c, String path) throws IOException, JSONException {
        return new JSONArray(request(c, "GET", path, null));
    }

    static JSONObject post(Context c, String path, JSONObject body) throws IOException, JSONException {
        return new JSONObject(request(c, "POST", path, body != null ? body : new JSONObject()));
    }

    // DRF 에러 형식: {"detail": "..."} 또는 {"필드": ["메시지"]}
    private static String errorText(int code, String body) {
        try {
            JSONObject o = new JSONObject(body);
            if (o.has("detail")) {
                return o.optString("detail");
            }
            StringBuilder sb = new StringBuilder();
            Iterator<String> keys = o.keys();
            while (keys.hasNext()) {
                String k = keys.next();
                Object v = o.get(k);
                String msg = v instanceof JSONArray ? join((JSONArray) v) : String.valueOf(v);
                if (sb.length() > 0) {
                    sb.append('\n');
                }
                sb.append(k).append(": ").append(msg);
            }
            if (sb.length() > 0) {
                return sb.toString();
            }
        } catch (JSONException ignored) {
            // HTML 에러 페이지 등
        }
        return "HTTP " + code;
    }

    static String message(Exception e) {
        if (e instanceof ApiException) {
            return e.getMessage();
        }
        if (e instanceof IOException) {
            return "서버에 연결할 수 없습니다 (" + e.getMessage() + ")";
        }
        if (e instanceof JSONException) {
            return "응답 형식이 올바르지 않습니다";
        }
        return String.valueOf(e);
    }

    // ---------------------------------------------------------------- 백그라운드 실행

    static <T> void async(Activity a, Work<T> work, Done<T> done) {
        async(a, work, done, null);
    }

    /** work를 백그라운드 스레드에서 실행하고 결과를 UI 스레드로 전달 (화면이 닫혔으면 버림). 401이면 로그인 화면으로 */
    static <T> void async(Activity a, Work<T> work, Done<T> done, Done<Exception> fail) {
        EXEC.execute(() -> {
            try {
                T result = work.run();
                MAIN.post(() -> {
                    if (!a.isFinishing() && !a.isDestroyed()) {
                        done.done(result);
                    }
                });
            } catch (Exception e) {
                Log.w(TAG, "request failed", e);
                MAIN.post(() -> {
                    if (a.isFinishing() || a.isDestroyed()) {
                        return;
                    }
                    if (e instanceof ApiException && ((ApiException) e).code == 401 && !(a instanceof LoginActivity)) {
                        logout(a);
                        Toast.makeText(a, "로그인 정보가 유효하지 않습니다. 다시 로그인하세요.", Toast.LENGTH_LONG).show();
                        a.startActivity(new Intent(a, LoginActivity.class)
                                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK));
                        return;
                    }
                    if (fail != null) {
                        fail.done(e);
                    } else {
                        Toast.makeText(a, message(e), Toast.LENGTH_LONG).show();
                    }
                });
            }
        });
    }

    // ---------------------------------------------------------------- JSON (null 값은 org.json이 "null" 문자열로 주므로 직접 처리)

    static String str(JSONObject o, String key) {
        return o == null || o.isNull(key) ? null : o.optString(key, null);
    }

    static JSONObject obj(JSONObject o, String key) {
        return o == null || o.isNull(key) ? null : o.optJSONObject(key);
    }

    static boolean has(JSONObject o, String key) {
        return o != null && o.has(key) && !o.isNull(key);
    }

    /** ["a","b"] → "a, b" */
    static String join(JSONArray arr) {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; arr != null && i < arr.length(); i++) {
            if (sb.length() > 0) {
                sb.append(", ");
            }
            sb.append(arr.opt(i));
        }
        return sb.toString();
    }

    // ---------------------------------------------------------------- 이미지

    /** 이미지 내려받기. 목격 사진은 인증이 필요한 서버 뷰라 우리 서버면 토큰 헤더를 붙임 (contracts §5.2) */
    static byte[] download(Context c, String imageUrl) throws IOException {
        String u = url(c, imageUrl);
        HttpURLConnection conn = (HttpURLConnection) new URL(u).openConnection();
        if (ourServer(c, u) && token(c) != null) {
            conn.setRequestProperty("Authorization", "Token " + token(c));
        }
        conn.setConnectTimeout(5000);
        conn.setReadTimeout(20000);
        try (InputStream in = conn.getInputStream()) {
            return readAll(in);
        } finally {
            conn.disconnect();
        }
    }

    /** 이미지 주소 → Bitmap (가로 reqWidth 근처로 줄여 읽고 캐시) */
    static Bitmap loadBitmap(Context c, String url, int reqWidth) throws IOException {
        String key = url + "@" + reqWidth;
        Bitmap b = CACHE.get(key);
        if (b != null) {
            return b;
        }
        b = decodeSampled(download(c, url), reqWidth);
        if (b == null) {
            throw new IOException("이미지를 읽지 못했습니다: " + url);
        }
        CACHE.put(key, b);
        return b;
    }

    /** RecyclerView 행에서 쓰는 비동기 이미지 표시 (행이 재사용되면 tag로 옛 요청 결과를 버림) */
    static void loadImage(ImageView iv, String url, int reqWidth) {
        iv.setTag(url);
        if (url == null || url.isEmpty()) {
            iv.setImageDrawable(null);
            return;
        }
        Bitmap cached = CACHE.get(url + "@" + reqWidth);
        if (cached != null) {
            iv.setImageBitmap(cached);
            return;
        }
        iv.setImageDrawable(null);
        Context c = iv.getContext().getApplicationContext();
        EXEC.execute(() -> {
            if (!url.equals(iv.getTag())) {
                return;  // 기다리는 동안 행이 다른 사진으로 재사용됨 → 받지 않음
            }
            try {
                Bitmap b = loadBitmap(c, url, reqWidth);
                MAIN.post(() -> {
                    if (url.equals(iv.getTag())) {
                        iv.setImageBitmap(b);
                    }
                });
            } catch (IOException e) {
                Log.w(TAG, "image failed: " + url, e);
            }
        });
    }

    // 큰 이미지는 필요한 크기 근처까지 줄여서 읽음 (메모리 절약)
    static Bitmap decodeSampled(byte[] data, int reqWidth) {
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(data, 0, data.length, options);
        int inSampleSize = 1;
        while (options.outWidth / (inSampleSize * 2) >= reqWidth) {
            inSampleSize *= 2;
        }
        options.inJustDecodeBounds = false;
        options.inSampleSize = inSampleSize;
        return BitmapFactory.decodeByteArray(data, 0, data.length, options);
    }

    static byte[] readAll(InputStream is) throws IOException {
        ByteArrayOutputStream buffer = new ByteArrayOutputStream();
        byte[] chunk = new byte[8192];
        int n;
        while ((n = is.read(chunk)) != -1) {
            buffer.write(chunk, 0, n);
        }
        return buffer.toByteArray();
    }

    // ---------------------------------------------------------------- 지도

    /** GET /api/map/ (지도·카메라 좌표). 서버에 지도가 없으면(404) null */
    static JSONObject map(Context c) throws IOException, JSONException {
        try {
            return getObject(c, "/api/map/");
        } catch (ApiException e) {
            if (e.code == 404) {
                return null;
            }
            throw e;
        }
    }
}
