package com.example.photoviewer;

import android.content.Intent;
import android.os.Bundle;
import android.widget.TextView;

import androidx.recyclerview.widget.DividerItemDecoration;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import java.util.ArrayList;
import java.util.List;

/** 알림 목록: 진행 중인 내 수색의 새 목격 알림 (최신순). 누르면 확인 처리 후 해당 수색으로 */
public class AlertsActivity extends BaseActivity {
    private final List<SightingAdapter.Row<Models.Alert>> rows = new ArrayList<>();
    private SightingAdapter<Models.Alert> adapter;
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
        adapter = new SightingAdapter<>(rows, row -> {
            Models.Alert a = row.data;
            startActivity(new Intent(this, CandidatesActivity.class)
                    .putExtra(CandidatesActivity.EXTRA_CASE_ID, a.caseId)
                    .putExtra(CandidatesActivity.EXTRA_ALERT_ID, a.id));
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
            return ApiClient.alerts(this);
        }, this::show, e -> textStatus.setText(ApiClient.message(e)));
    }

    private void show(List<Models.Alert> alerts) {
        rows.clear();
        int unseen = 0;
        for (int i = alerts.size() - 1; i >= 0; i--) {  // 서버는 id 오름차순 → 최신이 위로
            Models.Alert a = alerts.get(i);
            Models.Sighting s = a.sighting;
            Models.Camera cam = s == null ? null : s.camera;
            boolean seen = a.seen;
            if (!seen) {
                unseen++;
            }
            rows.add(new SightingAdapter.Row<>(
                    s == null ? null : s.imageUrl,
                    (seen ? "" : "[새 알림] ") + a.caseTitle,
                    (cam == null ? "-" : cam.name) + " · " + Ui.time(s == null ? null : s.tBest)
                            + " · 점수 " + Ui.pct(a.score),
                    Vocab.describe(s == null ? null : s.attributes),
                    !seen, a));
        }
        adapter.notifyDataSetChanged();
        textStatus.setText(alerts.isEmpty() ? "진행 중인 수색의 알림이 없습니다" : "알림 " + alerts.size() + "건 (새 알림 " + unseen + "건)");
    }
}
