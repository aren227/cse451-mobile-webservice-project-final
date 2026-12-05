package com.example.photoviewer;

import android.os.Bundle;
import android.widget.ImageView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.Locale;

/**
 * 목격 기록 상세: 전체 프레임(에지가 bbox를 그려 보낸 사진) + 크롭 + 카메라·시각 + 인상착의.
 * 항상 이미지 획득 API(GET /api/sightings/{id}/)로 받아서 표시한다 (요구조건 3.2)
 */
public class SightingDetailActivity extends BaseActivity {
    static final String EXTRA_SIGHTING = "sighting";  // 목록의 Sighting JSON (받는 동안 먼저 보여 줄 값, id도 여기서)

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContent(R.layout.activity_sighting_detail, "목격 기록", true);
        int id = -1;
        String json = getIntent().getStringExtra(EXTRA_SIGHTING);
        if (json != null) {  // 목록에서 넘겨준 값을 먼저 보여 줌 (자리 표시)
            try {
                JSONObject s = new JSONObject(json);
                id = s.optInt("id", id);
                bind(s);
            } catch (JSONException e) {
                toast("목격 기록을 읽지 못했습니다");
            }
        }
        if (id < 0) {
            finish();
            return;
        }
        int sightingId = id;
        ApiClient.async(this, () -> {
            Vocab.ensure(this);
            return ApiClient.getObject(this, "/api/sightings/" + sightingId + "/");
        }, this::bind);
    }

    private void bind(JSONObject s) {
        JSONObject cam = s.optJSONObject("camera");
        setTitleText("목격 기록 #" + s.optInt("id"));
        ApiClient.loadImage(findViewById(R.id.image_frame), ApiClient.str(s, "frame_image_url"), 1080);
        ImageView crop = findViewById(R.id.image_crop);
        ApiClient.loadImage(crop, ApiClient.str(s, "image_url"), 256);

        JSONArray items = s.optJSONArray("yolo_items");
        String info = String.format(Locale.US, "트랙: %s\n카메라: %s (%s)\n베스트샷: %s\n구간: %s ~ %s\n에지: %s\n품질: %s\nYOLO 물체: %s",
                s.optString("track_id"), cam == null ? "-" : cam.optString("name"), cam == null ? "-" : cam.optString("id"),
                Ui.time(ApiClient.str(s, "t_best")), Ui.clock(ApiClient.str(s, "t_start")), Ui.clock(ApiClient.str(s, "t_end")),
                s.optString("edge_id"),
                s.isNull("quality") ? "-" : Ui.pct(s.optDouble("quality")),
                items == null || items.length() == 0 ? "없음" : ApiClient.join(items));
        ((TextView) findViewById(R.id.text_info)).setText(info);

        JSONObject attrs = s.optJSONObject("attributes");
        StringBuilder sb = new StringBuilder();
        for (String f : Vocab.FIELDS) {
            if (sb.length() > 0) {
                sb.append('\n');
            }
            sb.append(Vocab.fieldKo(f)).append(": ").append(Vocab.valueKo(f, ApiClient.str(attrs, f)));
        }
        ((TextView) findViewById(R.id.text_attrs)).setText(sb);
        String desc = ApiClient.str(s, "description_ko");
        String en = ApiClient.str(s, "sentence_en");
        ((TextView) findViewById(R.id.text_desc)).setText((desc == null || desc.isEmpty() ? "" : desc + "\n\n")
                + (en == null ? "" : en));
    }
}
