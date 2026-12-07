package com.example.photoviewer;

import android.os.Bundle;
import android.text.TextUtils;
import android.widget.ImageView;
import android.widget.TextView;

import java.util.Locale;
import java.util.Map;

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
            Models.Sighting s = Models.Sighting.parse(json);  // 읽지 못하면 null
            if (s != null) {
                id = s.id;
                bind(s);
            } else {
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
            return ApiClient.sighting(this, sightingId);
        }, this::bind);
    }

    private void bind(Models.Sighting s) {
        Models.Camera cam = s.camera;
        setTitleText("목격 기록 #" + s.id);
        ApiClient.loadImage(findViewById(R.id.image_frame), s.frameImageUrl, 1080);
        ImageView crop = findViewById(R.id.image_crop);
        ApiClient.loadImage(crop, s.imageUrl, 256);

        String info = String.format(Locale.US, "트랙: %s\n카메라: %s (%s)\n베스트샷: %s\n구간: %s ~ %s\n에지: %s\n품질: %s\nYOLO 물체: %s",
                s.trackId, cam == null ? "-" : cam.name, cam == null ? "-" : cam.id,
                Ui.time(s.tBest), Ui.clock(s.tStart), Ui.clock(s.tEnd),
                s.edgeId,
                s.quality == null ? "-" : Ui.pct(s.quality),
                s.yoloItems.isEmpty() ? "없음" : TextUtils.join(", ", s.yoloItems));
        ((TextView) findViewById(R.id.text_info)).setText(info);

        Map<String, String> attrs = s.attributes;
        StringBuilder sb = new StringBuilder();
        for (String f : Vocab.FIELDS) {
            if (sb.length() > 0) {
                sb.append('\n');
            }
            sb.append(Vocab.fieldKo(f)).append(": ").append(Vocab.valueKo(f, attrs == null ? null : attrs.get(f)));
        }
        ((TextView) findViewById(R.id.text_attrs)).setText(sb);
        String desc = s.descriptionKo;
        String en = s.sentenceEn;
        ((TextView) findViewById(R.id.text_desc)).setText((desc == null || desc.isEmpty() ? "" : desc + "\n\n")
                + (en == null ? "" : en));
    }
}
