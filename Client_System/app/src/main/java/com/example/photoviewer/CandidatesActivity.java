package com.example.photoviewer;

import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.LayoutInflater;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.TextView;

import androidx.annotation.NonNull;
import androidx.appcompat.app.AlertDialog;
import androidx.core.content.ContextCompat;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import com.google.android.material.chip.ChipGroup;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** 3. 후보 목록: 크롭 사진, 유사도 %, 속성 칩, 마지막 목격 카메라·시각. 다시 검색(rerank). 끝난 수색은 읽기만 */
public class CandidatesActivity extends BaseActivity {
    static final String EXTRA_CASE_ID = "case_id";
    static final String EXTRA_ALERT_ID = "alert_id";  // 알림을 눌러 열었을 때
    private static final long PENDING_RELOAD_MS = 3000;

    private int caseId;
    private JSONObject caseJson;
    private final List<JSONObject> cands = new ArrayList<>();
    private CandAdapter adapter;
    private TextView textQuery, textMode, textMeta, textStatus;
    private boolean resumed;  // 화면이 가려진 동안에는 자동 새로고침을 예약하지 않음
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable reload = this::load;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContent(R.layout.activity_candidates, "후보 목록", true);
        textQuery = findViewById(R.id.text_query);
        textMode = findViewById(R.id.text_mode);
        textMeta = findViewById(R.id.text_meta);
        textStatus = findViewById(R.id.text_status);
        RecyclerView recycler = findViewById(R.id.recycler);
        recycler.setLayoutManager(new LinearLayoutManager(this));
        adapter = new CandAdapter();
        recycler.setAdapter(adapter);
        handleIntent(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIntent(intent);  // load()는 바로 뒤 onResume에서
    }

    private void handleIntent(Intent intent) {
        caseId = intent.getIntExtra(EXTRA_CASE_ID, -1);
        int alertId = intent.getIntExtra(EXTRA_ALERT_ID, -1);
        if (alertId >= 0) {
            markSeen(this, alertId);
            intent.removeExtra(EXTRA_ALERT_ID);
        }
    }

    /** POST /api/alerts/{id}/seen/ (실패해도 화면에는 영향 없음) */
    static void markSeen(BaseActivity a, int alertId) {
        ApiClient.EXEC.execute(() -> {
            try {
                ApiClient.post(a, "/api/alerts/" + alertId + "/seen/", null);
            } catch (Exception ignored) {
                // 다음 폴링 때 다시 보이면 그때 처리
            }
        });
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        load();  // 돌아올 때마다 최신 상태로
    }

    @Override
    protected void onPause() {
        super.onPause();
        resumed = false;
        handler.removeCallbacks(reload);
    }

    private void load() {
        handler.removeCallbacks(reload);
        ApiClient.async(this, () -> {
            Vocab.ensure(this);
            return ApiClient.getObject(this, "/api/cases/" + caseId + "/");
        }, this::bind, e -> {
            textStatus.setVisibility(View.VISIBLE);
            // 수색은 만든 사람·관리자만 볼 수 있음 (다른 수색자의 수색이면 404)
            textStatus.setText(e instanceof ApiClient.ApiException && ((ApiClient.ApiException) e).code == 404
                    ? "이 수색을 찾을 수 없습니다 (삭제됐거나 다른 수색자의 수색입니다)" : ApiClient.message(e));
        });
    }

    private void bind(JSONObject c) {
        caseJson = c;
        String status = ApiClient.str(c, "status");
        boolean ready = "ready".equals(ApiClient.str(c, "emb_status"));
        setTitleText(c.optString("title"));
        textQuery.setText("찾는 사람: " + Vocab.describe(c.optJSONObject("query_attrs")));
        textMode.setText("후보 " + (arrLen(c)) + "명 · " + Ui.statusKo(status) + " · " + Ui.embKo(ApiClient.str(c, "emb_status")));
        textMode.setTextColor(ContextCompat.getColor(this, ready ? R.color.chip_match : R.color.accent));
        StringBuilder meta = new StringBuilder();
        if (ApiClient.has(c, "missing_time")) {
            meta.append("실종 ").append(Ui.minute(ApiClient.str(c, "missing_time"))).append(" · ");
        }
        if (ApiClient.has(c, "last_x")) {
            meta.append(String.format(Locale.US, "마지막 위치 (%.0f, %.0f) 반경 %dm · ",
                    c.optDouble("last_x"), c.optDouble("last_y"), Math.round(c.optDouble("radius_m"))));
        }
        meta.append("등록 ").append(Ui.minute(ApiClient.str(c, "created_at")));
        textMeta.setText(meta);

        cands.clear();
        JSONArray arr = c.optJSONArray("candidates");
        for (int i = 0; arr != null && i < arr.length(); i++) {
            cands.add(arr.optJSONObject(i));
        }
        adapter.notifyDataSetChanged();
        boolean active = "active".equals(status);
        if (cands.isEmpty()) {
            textStatus.setVisibility(View.VISIBLE);
            // 임베딩을 받아 순위를 매겼는데 후보가 없으면 = 기준 점수를 넘는 목격이 없음 (contracts §5.3)
            textStatus.setText(!ready ? (active ? "검색어 임베딩 대기 중… (에지가 켜져 있어야 후보가 나옵니다)"
                    : "검색 결과가 나오기 전에 끝난 수색입니다")
                    : "유사 후보 없음\n찾는 사람: " + Vocab.describe(c.optJSONObject("query_attrs"))
                    + "\n시간·반경 안에서 기준 점수를 넘는 목격이 없습니다. 반경을 넓히거나 잠시 후 다시 검색하세요.");
        } else {
            textStatus.setVisibility(View.GONE);
        }
        invalidateOptionsMenu();
        // 임베딩이 아직이면 에지가 보낼 때까지 자동 새로고침
        if (resumed && active && !ready) {
            handler.postDelayed(reload, PENDING_RELOAD_MS);
        }
    }

    private static int arrLen(JSONObject c) {
        JSONArray a = c.optJSONArray("candidates");
        return a == null ? 0 : a.length();
    }

    private void openDetail(int candId) {
        startActivity(new Intent(this, PersonDetailActivity.class)
                .putExtra(EXTRA_CASE_ID, caseId)
                .putExtra(PersonDetailActivity.EXTRA_CANDIDATE_ID, candId));
    }

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        getMenuInflater().inflate(R.menu.menu_candidates, menu);
        return true;
    }

    @Override
    public boolean onPrepareOptionsMenu(Menu menu) {
        // 끝난 수색은 읽기만. 다시 검색은 임베딩을 받은 뒤에만 (없으면 서버가 400)
        boolean active = caseJson != null && "active".equals(ApiClient.str(caseJson, "status"));
        menu.findItem(R.id.action_rerank).setVisible(active && "ready".equals(ApiClient.str(caseJson, "emb_status")));
        menu.findItem(R.id.action_close).setVisible(active);
        return super.onPrepareOptionsMenu(menu);
    }

    @Override
    public boolean onOptionsItemSelected(@NonNull MenuItem item) {
        int id = item.getItemId();
        if (id == R.id.action_rerank) {
            rerank();
        } else if (id == R.id.action_refresh) {
            load();
        } else if (id == R.id.action_close) {
            new AlertDialog.Builder(this)
                    .setTitle("수색 종료")
                    .setMessage("찾지 못한 상태로 수색을 종료할까요?")
                    .setPositiveButton("종료", (d, w) -> ApiClient.async(this,
                            () -> ApiClient.post(this, "/api/cases/" + caseId + "/close/", null),
                            c -> {
                                toast("수색을 종료했습니다");
                                MainActivity.showEnded(this);
                            }))
                    .setNegativeButton("취소", null)
                    .show();
        } else {
            return super.onOptionsItemSelected(item);
        }
        return true;
    }

    // 그 사이 새로 들어온 목격까지 반영해 다시 순위
    private void rerank() {
        toast("다시 검색 중…");
        ApiClient.async(this, () -> ApiClient.post(this, "/api/cases/" + caseId + "/rerank/", null), c -> {
            bind(c);
            toast("다시 검색했습니다");
        });
    }

    private class CandAdapter extends RecyclerView.Adapter<CandAdapter.Holder> {
        class Holder extends RecyclerView.ViewHolder {
            final ImageView crop;
            final TextView rank, score, confirmed, detail, last;
            final ChipGroup chips;

            Holder(View v) {
                super(v);
                crop = v.findViewById(R.id.image_crop);
                rank = v.findViewById(R.id.text_rank);
                score = v.findViewById(R.id.text_score);
                confirmed = v.findViewById(R.id.text_confirmed);
                detail = v.findViewById(R.id.text_detail);
                last = v.findViewById(R.id.text_last);
                chips = v.findViewById(R.id.chips);
            }
        }

        @NonNull
        @Override
        public Holder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
            return new Holder(LayoutInflater.from(parent.getContext()).inflate(R.layout.item_candidate, parent, false));
        }

        @Override
        public void onBindViewHolder(@NonNull Holder h, int position) {
            JSONObject cand = cands.get(position);
            JSONObject rep = ApiClient.obj(cand, "rep_sighting");
            JSONObject last = ApiClient.obj(cand, "last_sighting");
            double score = cand.optDouble("score");
            ApiClient.loadImage(h.crop, ApiClient.str(rep, "image_url"), 256);
            h.rank.setText(cand.optInt("rank") + "위");
            h.score.setText(Ui.pct(score));
            h.score.setTextColor(Ui.scoreColor(CandidatesActivity.this, score));
            h.confirmed.setVisibility(cand.optBoolean("confirmed") ? View.VISIBLE : View.GONE);
            h.detail.setText("속성 " + Ui.pct(cand.optDouble("attr_score")) + " · 외형 " + Ui.pct(cand.optDouble("emb_score"))
                    + " · 목격 " + cand.optInt("num_sightings") + "회");
            Ui.bindAttrChips(h.chips, caseJson == null ? null : caseJson.optJSONObject("query_attrs"),
                    ApiClient.obj(cand, "matched_attrs"), rep == null ? null : rep.optJSONObject("attributes"));
            if (last != null) {
                JSONObject cam = last.optJSONObject("camera");
                h.last.setText("마지막 목격: " + (cam == null ? "-" : cam.optString("name")) + " · " + Ui.clock(ApiClient.str(last, "t_best")));
            } else {
                h.last.setText("");
            }
            h.itemView.setOnClickListener(v -> openDetail(cand.optInt("id")));
        }

        @Override
        public int getItemCount() {
            return cands.size();
        }
    }
}
