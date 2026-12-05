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

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.IOException;

/**
 * 4. 인물 상세: RouteMapView(지도 + 카메라 + 시간순 동선 + 마지막 목격 + 수색 반경) + 시간순 목격 타임라인.
 * "이 사람 맞음" = 이 후보를 실종자로 표시하고 수색을 발견으로 끝냄 (POST /api/candidates/{id}/confirm/).
 * 끝난 수색은 읽기만 (버튼 숨김).
 */
public class PersonDetailActivity extends BaseActivity {
    static final String EXTRA_CANDIDATE_ID = "candidate_id";

    private int caseId, candId;
    private JSONObject caseJson;
    private RouteMapView mapView;
    private TextView textSummary;
    private ChipGroup chips;
    private Button btnConfirm;
    private LinearLayout timeline;

    private static class Data {
        JSONObject caseJson, cand, route, map;
        Bitmap mapBitmap;
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContent(R.layout.activity_person_detail, "인물 상세", true);
        caseId = getIntent().getIntExtra(CandidatesActivity.EXTRA_CASE_ID, -1);
        candId = getIntent().getIntExtra(EXTRA_CANDIDATE_ID, -1);
        mapView = findViewById(R.id.route_map);
        textSummary = findViewById(R.id.text_summary);
        chips = findViewById(R.id.chips);
        btnConfirm = findViewById(R.id.btn_confirm);
        timeline = findViewById(R.id.timeline);
        ((TextView) findViewById(R.id.text_legend)).setText(
                "번호 = 시간순 목격 · 빨강 = 마지막 목격 · 파란 원 = 수색 반경 · 회색 부채꼴 = 카메라 시야");
        btnConfirm.setOnClickListener(v -> confirm());
        load();
    }

    private void load() {
        btnConfirm.setVisibility(View.GONE);
        ApiClient.async(this, () -> {
            Vocab.ensure(this);
            Data d = new Data();
            d.caseJson = ApiClient.getObject(this, "/api/cases/" + caseId + "/");
            JSONArray arr = d.caseJson.optJSONArray("candidates");
            for (int i = 0; arr != null && i < arr.length(); i++) {
                if (arr.getJSONObject(i).optInt("id") == candId) {
                    d.cand = arr.getJSONObject(i);
                }
            }
            if (d.cand == null) {
                throw new IOException("후보 목록이 갱신되어 이 후보가 없습니다. 후보 목록에서 다시 고르세요.");
            }
            d.route = ApiClient.getObject(this, "/api/candidates/" + candId + "/route/");
            d.map = ApiClient.map(this);
            if (d.map != null) {
                d.mapBitmap = ApiClient.loadBitmap(this, d.map.getString("image_url"), 2048);
            }
            return d;
        }, d -> {
            caseJson = d.caseJson;
            mapView.setMap(d.mapBitmap, d.map);
            if (ApiClient.has(caseJson, "last_x")) {
                mapView.setCircle(caseJson.optDouble("last_x"), caseJson.optDouble("last_y"), caseJson.optDouble("radius_m"));
            }
            bindCandidate(d.cand);
            bindRoute(d.route);
        }, e -> {
            toast(ApiClient.message(e));
            if (e.getMessage() != null && e.getMessage().startsWith("후보 목록이 갱신")) {
                finish();
            }
        });
    }

    private void bindCandidate(JSONObject c) {
        boolean active = "active".equals(ApiClient.str(caseJson, "status"));
        setTitleText("인물 상세 · " + c.optInt("rank") + "위 " + Ui.pct(c.optDouble("score"))
                + (active ? "" : " (" + Ui.statusKo(ApiClient.str(caseJson, "status")) + ")"));
        textSummary.setText("유사도 " + Ui.pct(c.optDouble("score")) + " (속성 " + Ui.pct(c.optDouble("attr_score"))
                + " · 외형 " + Ui.pct(c.optDouble("emb_score")) + ") · 목격 " + c.optInt("num_sightings") + "회"
                + (c.optBoolean("confirmed") ? " · 확인됨 (실종자)" : ""));
        JSONObject rep = ApiClient.obj(c, "rep_sighting");
        Ui.bindAttrChips(chips, caseJson.optJSONObject("query_attrs"), ApiClient.obj(c, "matched_attrs"),
                rep == null ? null : rep.optJSONObject("attributes"));
        btnConfirm.setVisibility(active ? View.VISIBLE : View.GONE);  // 끝난 수색은 읽기만
    }

    private void bindRoute(JSONObject route) {
        JSONArray points = route.optJSONArray("points");
        mapView.setRoute(points);
        timeline.removeAllViews();
        LayoutInflater inflater = LayoutInflater.from(this);
        int n = points == null ? 0 : points.length();
        for (int i = 0; i < n; i++) {
            JSONObject p = points.optJSONObject(i);
            JSONObject s = p.optJSONObject("sighting");
            View row = inflater.inflate(R.layout.item_route_point, timeline, false);
            boolean last = i == n - 1;
            TextView num = row.findViewById(R.id.text_number);
            num.setText(String.valueOf(i + 1));
            num.setBackgroundTintList(ColorStateList.valueOf(last ? RouteMapView.COLOR_LAST : RouteMapView.COLOR_POINT));
            ApiClient.loadImage(row.findViewById(R.id.image_crop), ApiClient.str(s, "image_url"), 256);
            JSONObject cam = s == null ? null : s.optJSONObject("camera");
            ((TextView) row.findViewById(R.id.text_title)).setText(
                    (cam == null ? p.optString("camera_id") : cam.optString("name") + " (" + cam.optString("id") + ")")
                            + (last ? " — 마지막 목격" : ""));
            ((TextView) row.findViewById(R.id.text_time)).setText(Ui.time(ApiClient.str(s, "t_best"))
                    + "  (" + Ui.clock(ApiClient.str(s, "t_start")) + " ~ " + Ui.clock(ApiClient.str(s, "t_end")) + ")");
            ((TextView) row.findViewById(R.id.text_attrs)).setText(Vocab.describe(s == null ? null : s.optJSONObject("attributes")));
            if (s != null) {
                row.setOnClickListener(v -> startActivity(new Intent(this, SightingDetailActivity.class)
                        .putExtra(SightingDetailActivity.EXTRA_SIGHTING, s.toString())));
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
                        () -> ApiClient.post(this, "/api/candidates/" + candId + "/confirm/", null),
                        c -> {
                            toast("발견으로 수색을 끝냈습니다");
                            MainActivity.showEnded(this);
                        }))
                .setNegativeButton("취소", null)
                .show();
    }
}
