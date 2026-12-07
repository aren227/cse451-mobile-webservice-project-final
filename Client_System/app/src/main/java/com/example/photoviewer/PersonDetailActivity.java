package com.example.photoviewer;

import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import androidx.appcompat.app.AlertDialog;

import com.google.android.material.chip.ChipGroup;

import java.io.IOException;
import java.util.List;

/**
 * 4. 인물 상세: RouteMapView(지도 + 카메라 + 시간순 동선 + 마지막 목격) + 시간순 목격 타임라인.
 * "이 사람 맞음" = 이 후보를 실종자로 표시하고 수색을 발견으로 끝냄 (POST /api/candidates/{id}/confirm/).
 * 끝난 수색은 읽기만 (버튼 숨김).
 */
public class PersonDetailActivity extends BaseActivity {
    static final String EXTRA_CANDIDATE_ID = "candidate_id";

    private int caseId, candId;
    private Models.SearchCase searchCase;
    private RouteMapView mapView;
    private TextView textSummary;
    private ChipGroup chips;
    private Button btnConfirm;
    private LinearLayout timeline;

    private static class Data {
        Models.SearchCase searchCase;
        Models.Candidate cand;
        Models.Route route;
        Models.MapInfo map;
        Bitmap mapBitmap;
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContent(R.layout.activity_person_detail, "인물 상세", true);
        caseId = getIntent().getIntExtra(CandidatesActivity.EXTRA_CASE_ID, -1);
        candId = getIntent().getIntExtra(EXTRA_CANDIDATE_ID, -1);
        int alertId = getIntent().getIntExtra(CandidatesActivity.EXTRA_ALERT_ID, -1);
        if (alertId >= 0) {  // 알림을 눌러 열었을 때
            CandidatesActivity.markSeen(this, alertId);
        }
        mapView = findViewById(R.id.route_map);
        textSummary = findViewById(R.id.text_summary);
        chips = findViewById(R.id.chips);
        btnConfirm = findViewById(R.id.btn_confirm);
        timeline = findViewById(R.id.timeline);
        ((TextView) findViewById(R.id.text_legend)).setText(
                "번호 = 시간순 목격 · 빨강 = 마지막 목격 · 회색 부채꼴 = 카메라 시야");
        btnConfirm.setOnClickListener(v -> confirm());
        load();
    }

    private void load() {
        btnConfirm.setVisibility(View.GONE);
        ApiClient.async(this, () -> {
            Vocab.ensure(this);
            Data d = new Data();
            d.searchCase = ApiClient.caseDetail(this, caseId);
            for (Models.Candidate c : d.searchCase.candidates) {
                if (c.id == candId) {
                    d.cand = c;
                }
            }
            if (d.cand == null) {
                throw new IOException("후보 목록이 갱신되어 이 후보가 없습니다. 후보 목록에서 다시 고르세요.");
            }
            d.route = ApiClient.route(this, candId);
            d.map = ApiClient.map(this);
            if (d.map != null) {
                d.mapBitmap = ApiClient.loadBitmap(this, d.map.imageUrl, 2048);
            }
            return d;
        }, d -> {
            searchCase = d.searchCase;
            mapView.setMap(d.mapBitmap, d.map);
            bindCandidate(d.cand);
            bindRoute(d.route);
        }, e -> {
            toast(ApiClient.message(e));
            if (e.getMessage() != null && e.getMessage().startsWith("후보 목록이 갱신")) {
                finish();
            }
        });
    }

    private void bindCandidate(Models.Candidate c) {
        boolean active = "active".equals(searchCase.status);
        setTitleText("인물 상세 · " + c.rank + "위 " + Ui.pct(c.score)
                + (active ? "" : " (" + Ui.statusKo(searchCase.status) + ")"));
        textSummary.setText("유사도 " + Ui.pct(c.score) + " (속성 " + Ui.pct(c.attrScore)
                + " · 외형 " + Ui.pct(c.embScore) + ") · 목격 " + c.numSightings + "회"
                + (c.confirmed ? " · 확인됨 (실종자)" : ""));
        Models.Sighting rep = c.repSighting;
        Ui.bindAttrChips(chips, searchCase.queryAttrs, c.matchedAttrs, rep == null ? null : rep.attributes);
        btnConfirm.setVisibility(active ? View.VISIBLE : View.GONE);  // 끝난 수색은 읽기만
    }

    private void bindRoute(Models.Route route) {
        List<Models.RoutePoint> points = route.points;
        mapView.setRoute(points);
        timeline.removeAllViews();
        LayoutInflater inflater = LayoutInflater.from(this);
        int n = points.size();
        for (int i = 0; i < n; i++) {
            Models.RoutePoint p = points.get(i);
            Models.Sighting s = p.sighting;
            View row = inflater.inflate(R.layout.item_route_point, timeline, false);
            boolean last = i == n - 1;
            TextView num = row.findViewById(R.id.text_number);
            num.setText(String.valueOf(i + 1));
            num.setBackgroundTintList(ColorStateList.valueOf(last ? RouteMapView.COLOR_LAST : RouteMapView.COLOR_POINT));
            ApiClient.loadImage(row.findViewById(R.id.image_crop), s == null ? null : s.imageUrl, 256);
            Models.Camera cam = s == null ? null : s.camera;
            ((TextView) row.findViewById(R.id.text_title)).setText(
                    (cam == null ? p.cameraId : cam.name + " (" + cam.id + ")")
                            + (last ? " — 마지막 목격" : ""));
            ((TextView) row.findViewById(R.id.text_time)).setText(Ui.time(s == null ? null : s.tBest)
                    + "  (" + Ui.clock(s == null ? null : s.tStart) + " ~ " + Ui.clock(s == null ? null : s.tEnd) + ")");
            ((TextView) row.findViewById(R.id.text_attrs)).setText(Vocab.describe(s == null ? null : s.attributes));
            if (s != null) {
                row.setOnClickListener(v -> startActivity(new Intent(this, SightingDetailActivity.class)
                        .putExtra(SightingDetailActivity.EXTRA_SIGHTING, s.toJson())));
            }
            timeline.addView(row);
        }
        if (n == 0) {
            TextView empty = new TextView(this);
            empty.setText("동선 기록이 없습니다");
            empty.setPadding(24, 24, 24, 24);
            timeline.addView(empty);
        }
    }

    // "이 사람 맞음": 이 후보를 실종자로 표시하고 수색을 발견으로 끝냄 → 메인 "종료" 탭
    private void confirm() {
        new AlertDialog.Builder(this)
                .setTitle("이 사람 맞음 — 발견")
                .setMessage("이 사람을 실종자로 표시하고 수색을 발견으로 끝낼까요?\n(끝난 수색은 읽기만 가능하고 새 목격 알림도 멈춥니다)")
                .setPositiveButton("발견 처리", (d, w) -> ApiClient.async(this,
                        () -> ApiClient.confirmCandidate(this, candId),
                        c -> {
                            toast("발견으로 수색을 끝냈습니다");
                            MainActivity.showEnded(this);
                        }))
                .setNegativeButton("취소", null)
                .show();
    }
}
