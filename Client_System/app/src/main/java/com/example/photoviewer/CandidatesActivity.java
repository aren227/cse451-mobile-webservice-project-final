package com.example.photoviewer;

import android.content.Context;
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

import java.util.ArrayList;
import java.util.List;

/** 3. 후보 목록: 크롭 사진, 유사도 %, 속성 칩, 마지막 목격 카메라·시각. 다시 검색(rerank). 끝난 수색은 읽기만 */
public class CandidatesActivity extends BaseActivity {
    static final String EXTRA_CASE_ID = "case_id";
    static final String EXTRA_ALERT_ID = "alert_id";  // 알림을 눌러 열었을 때
    private static final long PENDING_RELOAD_MS = 3000;
    private static final long LIVE_RELOAD_MS = 10000;  // 진행 중 수색: 새 목격이 후보에 붙거나 새 후보가 생기므로

    private int caseId;
    private Models.SearchCase searchCase;
    private final List<Models.Candidate> cands = new ArrayList<>();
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

    /** 알림을 눌렀을 때 열 화면: 그 기록이 들어간 후보(인물 상세), 후보가 없으면("다시 검색"으로 빠짐) 후보 목록 */
    static Intent alertIntent(Context c, Models.Alert a) {
        Intent i = a.candidateId == null
                ? new Intent(c, CandidatesActivity.class)
                : new Intent(c, PersonDetailActivity.class).putExtra(PersonDetailActivity.EXTRA_CANDIDATE_ID, a.candidateId);
        return i.putExtra(EXTRA_CASE_ID, a.caseId).putExtra(EXTRA_ALERT_ID, a.id);
    }

    /** POST /api/alerts/{id}/seen/ (실패해도 화면에는 영향 없음) */
    static void markSeen(BaseActivity a, int alertId) {
        ApiClient.EXEC.execute(() -> {
            try {
                ApiClient.markAlertSeen(a, alertId);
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
            return ApiClient.caseDetail(this, caseId);
        }, this::bind, e -> {
            textStatus.setVisibility(View.VISIBLE);
            // 수색은 만든 사람·관리자만 볼 수 있음 (다른 수색자의 수색이면 404)
            textStatus.setText(e instanceof ApiClient.ApiException && ((ApiClient.ApiException) e).code == 404
                    ? "이 수색을 찾을 수 없습니다 (삭제됐거나 다른 수색자의 수색입니다)" : ApiClient.message(e));
        });
    }

    private void bind(Models.SearchCase c) {
        searchCase = c;
        String status = c.status;
        boolean ready = "ready".equals(c.embStatus);
        setTitleText(c.title);
        textQuery.setText("찾는 사람: " + Vocab.describe(c.queryAttrs));
        textMode.setText("후보 " + c.candidates.size() + "명 · " + Ui.statusKo(status) + " · " + Ui.embKo(c.embStatus));
        textMode.setTextColor(ContextCompat.getColor(this, ready ? R.color.chip_match : R.color.accent));
        StringBuilder meta = new StringBuilder();
        if (c.missingTime != null) {
            meta.append("실종 ").append(Ui.minute(c.missingTime)).append(" · ");
        }
        meta.append("등록 ").append(Ui.minute(c.createdAt));
        textMeta.setText(meta);

        cands.clear();
        cands.addAll(c.candidates);
        adapter.notifyDataSetChanged();
        boolean active = "active".equals(status);
        if (cands.isEmpty()) {
            textStatus.setVisibility(View.VISIBLE);
            // 임베딩을 받아 순위를 매겼는데 후보가 없으면 = 기준 점수를 넘는 목격이 없음 (contracts §5.3)
            textStatus.setText(!ready ? (active ? "검색어 임베딩 대기 중… (에지가 켜져 있어야 후보가 나옵니다)"
                    : "검색 결과가 나오기 전에 끝난 수색입니다")
                    : "유사 후보 없음\n찾는 사람: " + Vocab.describe(c.queryAttrs)
                    + "\n시간 범위 안에서 기준 점수를 넘는 목격이 없습니다. 잠시 후 다시 검색하세요.");
        } else {
            textStatus.setVisibility(View.GONE);
        }
        invalidateOptionsMenu();
        // 자동 새로고침: 임베딩이 아직이면 에지가 보낼 때까지 3초마다, 진행 중이면 새 목격 반영을 위해 10초마다
        if (resumed && active) {
            handler.postDelayed(reload, ready ? LIVE_RELOAD_MS : PENDING_RELOAD_MS);
        }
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
        boolean active = searchCase != null && "active".equals(searchCase.status);
        menu.findItem(R.id.action_rerank).setVisible(active && "ready".equals(searchCase.embStatus));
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
                            () -> ApiClient.closeCase(this, caseId),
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
        ApiClient.async(this, () -> ApiClient.rerank(this, caseId), c -> {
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
            Models.Candidate cand = cands.get(position);
            Models.Sighting rep = cand.repSighting;
            Models.Sighting last = cand.lastSighting;
            ApiClient.loadImage(h.crop, rep == null ? null : rep.imageUrl, 256);
            h.rank.setText(cand.rank + "위");
            h.score.setText(Ui.pct(cand.score));
            h.score.setTextColor(Ui.scoreColor(CandidatesActivity.this, cand.score));
            h.confirmed.setVisibility(cand.confirmed ? View.VISIBLE : View.GONE);
            h.detail.setText("속성 " + Ui.pct(cand.attrScore) + " · 외형 " + Ui.pct(cand.embScore)
                    + " · 목격 " + cand.numSightings + "회");
            Ui.bindAttrChips(h.chips, searchCase == null ? null : searchCase.queryAttrs,
                    cand.matchedAttrs, rep == null ? null : rep.attributes);
            if (last != null) {
                Models.Camera cam = last.camera;
                h.last.setText("마지막 목격: " + (cam == null ? "-" : cam.name) + " · " + Ui.clock(last.tBest));
            } else {
                h.last.setText("");
            }
            h.itemView.setOnClickListener(v -> openDetail(cand.id));
        }

        @Override
        public int getItemCount() {
            return cands.size();
        }
    }
}
