package com.example.photoviewer;

import android.content.Intent;
import android.os.Bundle;
import android.view.View;
import android.widget.AdapterView;
import android.widget.ArrayAdapter;
import android.widget.Spinner;
import android.widget.TextView;

import androidx.annotation.NonNull;
import androidx.recyclerview.widget.DividerItemDecoration;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** 이미지 목록 (공통 요구사항): GET /api/sightings/ 페이지 단위로 계속 불러오기 + 카메라 필터 → 상세 */
public class SightingListActivity extends BaseActivity {
    private static final int PAGE_SIZE = 20;

    private final List<SightingAdapter.Row> rows = new ArrayList<>();
    private final List<String> cameraIds = new ArrayList<>();  // 0번 = 전체(null)
    private SightingAdapter adapter;
    private TextView textStatus;
    private Spinner spinner;
    private String nextUrl;
    private boolean loading;
    private int generation;  // 필터를 바꾸면 이전 요청 결과는 버림
    private int total;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContent(R.layout.activity_list, "목격 기록", true);
        textStatus = findViewById(R.id.text_status);
        spinner = findViewById(R.id.spinner_camera);
        RecyclerView recycler = findViewById(R.id.recycler);
        LinearLayoutManager lm = new LinearLayoutManager(this);
        recycler.setLayoutManager(lm);
        recycler.addItemDecoration(new DividerItemDecoration(this, DividerItemDecoration.VERTICAL));
        adapter = new SightingAdapter(rows, row -> startActivity(new Intent(this, SightingDetailActivity.class)
                .putExtra(SightingDetailActivity.EXTRA_SIGHTING, row.data.toString())));
        recycler.setAdapter(adapter);
        // 끝에 가까워지면 다음 페이지
        recycler.addOnScrollListener(new RecyclerView.OnScrollListener() {
            @Override
            public void onScrolled(@NonNull RecyclerView rv, int dx, int dy) {
                if (!loading && nextUrl != null && lm.findLastVisibleItemPosition() >= rows.size() - 4) {
                    loadPage(nextUrl);
                }
            }
        });
        loadCameras();
    }

    private void loadCameras() {
        ApiClient.async(this, () -> {
            Vocab.ensure(this);
            return ApiClient.getArray(this, "/api/cameras/");
        }, cams -> {
            List<String> labels = new ArrayList<>();
            cameraIds.clear();
            labels.add("전체 카메라");
            cameraIds.add(null);
            for (int i = 0; i < cams.length(); i++) {
                JSONObject c = cams.optJSONObject(i);
                labels.add(c.optString("name") + " (" + c.optString("id") + ")");
                cameraIds.add(c.optString("id"));
            }
            ArrayAdapter<String> a = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item, labels);
            a.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
            spinner.setAdapter(a);
            spinner.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
                @Override
                public void onItemSelected(AdapterView<?> parent, View view, int position, long id) {
                    reload();
                }

                @Override
                public void onNothingSelected(AdapterView<?> parent) {
                }
            });
        }, e -> {
            textStatus.setText(ApiClient.message(e));
            reload();
        });
    }

    private void reload() {
        generation++;
        rows.clear();
        adapter.notifyDataSetChanged();
        nextUrl = null;
        loading = false;
        int pos = spinner.getSelectedItemPosition();
        String cam = pos > 0 && pos < cameraIds.size() ? cameraIds.get(pos) : null;
        loadPage("/api/sightings/?page_size=" + PAGE_SIZE + (cam != null ? "&camera=" + cam : ""));
    }

    private void loadPage(String url) {
        loading = true;
        int gen = generation;
        textStatus.setText(rows.isEmpty() ? "불러오는 중…" : textStatus.getText());
        ApiClient.async(this, () -> ApiClient.getObject(this, url), page -> {
            if (gen != generation) {
                return;
            }
            loading = false;
            total = page.optInt("count");
            nextUrl = ApiClient.str(page, "next");
            JSONArray results = page.optJSONArray("results");
            int start = rows.size();
            for (int i = 0; results != null && i < results.length(); i++) {
                JSONObject s = results.optJSONObject(i);
                JSONObject cam = s.optJSONObject("camera");
                String desc = ApiClient.str(s, "description_ko");
                // 에지 터미널·웹 블로그와 같은 기록인지 알아볼 수 있게: 카메라, t_best, track_id(= edge_id 포함)
                rows.add(new SightingAdapter.Row(
                        ApiClient.str(s, "image_url"),
                        (cam == null ? "-" : cam.optString("name") + " (" + cam.optString("id") + ")") + " · " + Ui.time(ApiClient.str(s, "t_best")),
                        "트랙 " + s.optString("track_id") + " · #" + s.optInt("id"),
                        (desc == null || desc.isEmpty() ? Vocab.describe(s.optJSONObject("attributes")) : desc)
                                + String.format(Locale.US, " · 품질 %s", s.isNull("quality") ? "-" : Ui.pct(s.optDouble("quality"))),
                        false, s));
            }
            adapter.notifyItemRangeInserted(start, rows.size() - start);
            textStatus.setText(total == 0 ? "목격 기록이 없습니다" : "에지가 올린 목격 기록 " + total + "건 (시간순, " + rows.size() + "건 표시)");
        }, e -> {
            if (gen == generation) {
                loading = false;
                textStatus.setText(ApiClient.message(e));
            }
        });
    }
}
