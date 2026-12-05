package com.example.photoviewer;

import android.content.Intent;
import android.os.Bundle;
import android.widget.TextView;

import androidx.recyclerview.widget.DividerItemDecoration;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/** 알림 목록: 진행 중인 내 수색의 새 목격 알림 (최신순). 누르면 확인 처리 후 해당 수색으로 */
public class AlertsActivity extends BaseActivity {
    private final List<SightingAdapter.Row> rows = new ArrayList<>();
    private SightingAdapter adapter;
    private TextView textStatus;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContent(R.layout.activity_list, "새 목격 알림", true);
        findViewById(R.id.filter_row).setVisibility(android.view.View.GONE);
        textStatus = findViewById(R.id.text_status);
        RecyclerView recycler = findViewById(R.id.recycler);
        recycler.setLayoutManager(new LinearLayoutManager(this));
        recycler.addItemDecoration(new DividerItemDecoration(this, DividerItemDecoration.VERTICAL));
        adapter = new SightingAdapter(rows, row -> {
            JSONObject a = (JSONObject) row.data;
            startActivity(new Intent(this, CandidatesActivity.class)
                    .putExtra(CandidatesActivity.EXTRA_CASE_ID, a.optInt("case_id"))
                    .putExtra(CandidatesActivity.EXTRA_ALERT_ID, a.optInt("id")));
        });
        recycler.setAdapter(adapter);
    }

    @Override
    protected void onResume() {
        super.onResume();
        load();
    }

    private void load() {
        ApiClient.async(this, () -> {
            Vocab.ensure(this);
            return ApiClient.getArray(this, "/api/alerts/");
        }, this::show, e -> textStatus.setText(ApiClient.message(e)));
    }

    private void show(JSONArray alerts) {
        rows.clear();
        int unseen = 0;
        for (int i = alerts.length() - 1; i >= 0; i--) {  // 서버는 id 오름차순 → 최신이 위로
            JSONObject a = alerts.optJSONObject(i);
            JSONObject s = a.optJSONObject("sighting");
            JSONObject cam = s == null ? null : s.optJSONObject("camera");
            boolean seen = a.optBoolean("seen");
            if (!seen) {
                unseen++;
            }
            rows.add(new SightingAdapter.Row(
                    ApiClient.str(s, "image_url"),
                    (seen ? "" : "[새 알림] ") + a.optString("case_title"),
                    (cam == null ? "-" : cam.optString("name")) + " · " + Ui.time(ApiClient.str(s, "t_best"))
                            + " · 점수 " + Ui.pct(a.optDouble("score")),
                    Vocab.describe(s == null ? null : s.optJSONObject("attributes")),
                    !seen, a));
        }
        adapter.notifyDataSetChanged();
        textStatus.setText(alerts.length() == 0 ? "진행 중인 수색의 알림이 없습니다" : "알림 " + alerts.length() + "건 (새 알림 " + unseen + "건)");
    }
}
