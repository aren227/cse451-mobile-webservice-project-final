package com.example.photoviewer;

import android.content.Context;
import android.text.TextUtils;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.List;

/** 인상착의 어휘 (GET /api/vocab/ = common/attributes.json). 화면 표시용 한글 이름을 여기서 만든다 */
final class Vocab {
    // contracts §2 필드 순서
    static final String[] FIELDS = {"gender", "age_group", "top_type", "top_color", "bottom_type",
            "bottom_color", "hat", "bag", "carry"};
    static final String UNKNOWN = "unknown";

    private static volatile JSONObject vocab;  // 백그라운드에서 받고 UI 스레드에서 읽음

    private Vocab() {
    }

    /** 처음 한 번 서버에서 받아 둠 (백그라운드 스레드에서 호출) */
    static synchronized JSONObject ensure(Context c) throws IOException, JSONException {
        if (vocab == null) {
            vocab = ApiClient.getObject(c, "/api/vocab/");
        }
        return vocab;
    }

    /** 로그인(서버 변경) 때 비움 */
    static synchronized void clear() {
        vocab = null;
    }

    static boolean isColor(String field) {
        return "top_color".equals(field) || "bottom_color".equals(field);
    }

    private static JSONObject valuesOf(String field) {
        if (vocab == null) {
            return null;
        }
        if (isColor(field)) {
            return vocab.optJSONObject("colors");
        }
        JSONObject f = vocab.optJSONObject("fields") == null ? null : vocab.optJSONObject("fields").optJSONObject(field);
        return f == null ? null : f.optJSONObject("values");
    }

    /** 필드에 쓸 수 있는 값 (어휘 순서 그대로) */
    static List<String> values(String field) {
        List<String> out = new ArrayList<>();
        JSONObject vals = valuesOf(field);
        if (vals != null) {
            Iterator<String> it = vals.keys();
            while (it.hasNext()) {
                out.add(it.next());
            }
        }
        return out;
    }

    static String fieldKo(String field) {
        JSONObject fields = vocab == null ? null : vocab.optJSONObject("fields");
        JSONObject f = fields == null ? null : fields.optJSONObject(field);
        return f == null ? field : f.optString("ko", field);
    }

    static String valueKo(String field, String value) {
        if (value == null || value.isEmpty()) {
            return "미지정";
        }
        if (UNKNOWN.equals(value)) {
            return "알 수 없음";
        }
        JSONObject vals = valuesOf(field);
        JSONObject spec = vals == null ? null : vals.optJSONObject(value);
        return spec == null ? value : spec.optString("ko", value);
    }

    /** "청년(20~30대)" → "청년" 처럼 괄호 설명을 뺀 짧은 이름 */
    static String shortKo(String field, String value) {
        String s = valueKo(field, value);
        int p = s.indexOf('(');
        return p > 0 ? s.substring(0, p) : s;
    }

    /** 칩에 쓸 이름: 색은 "상의 회색", 없음은 "모자 없음" */
    static String chipLabel(String field, String value) {
        String s = shortKo(field, value);
        switch (field) {
            case "top_color":
                return "상의 " + s;
            case "bottom_color":
                return "하의 " + s;
            case "hat":
            case "bag":
            case "carry":
                return "none".equals(value) ? fieldKo(field) + " 없음" : s;
            default:
                return s;
        }
    }

    private static boolean known(String v) {
        return v != null && !v.isEmpty() && !UNKNOWN.equals(v);
    }

    /** 속성 → 한 줄 요약 ("회색 패딩 · 검정 긴바지 · 지팡이 · 노년 남성") */
    static String describe(JSONObject attrs) {
        if (attrs == null) {
            return "";
        }
        List<String> parts = new ArrayList<>();
        String[][] garments = {{"top_color", "top_type"}, {"bottom_color", "bottom_type"}};
        for (String[] g : garments) {
            String c = ApiClient.str(attrs, g[0]);
            String t = ApiClient.str(attrs, g[1]);
            String s = (known(c) ? shortKo(g[0], c) + " " : "") + (known(t) ? shortKo(g[1], t) : (known(c) ? fieldKo(g[1]).replace(" 종류", "") : ""));
            if (!s.trim().isEmpty()) {
                parts.add(s.trim());
            }
        }
        for (String f : new String[]{"hat", "bag", "carry"}) {
            String v = ApiClient.str(attrs, f);
            if (known(v) && !"none".equals(v)) {
                parts.add(shortKo(f, v));
            }
        }
        String age = ApiClient.str(attrs, "age_group");
        String gender = ApiClient.str(attrs, "gender");
        String who = ((known(age) ? shortKo("age_group", age) + " " : "") + (known(gender) ? shortKo("gender", gender) : "")).trim();
        if (!who.isEmpty()) {
            parts.add(who);
        }
        return parts.isEmpty() ? "(지정된 인상착의 없음)" : TextUtils.join(" · ", parts);
    }
}
