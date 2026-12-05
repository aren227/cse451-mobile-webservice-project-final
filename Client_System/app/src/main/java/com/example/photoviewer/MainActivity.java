package com.example.photoviewer;

import android.Manifest;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.LayoutInflater;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.view.ViewGroup;
import android.widget.TextView;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.core.content.ContextCompat;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import com.google.android.material.tabs.TabLayout;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** 1. 수색 목록 (메인): 진행 중/종료 탭, 새 수색 버튼, 새 알림 배지 */
public class MainActivity extends BaseActivity {
    private static final long REFRESH_MS = 10_000;
    private static final String EXTRA_SHOW_ENDED = "show_ended";  // 수색을 끝낸 뒤 "종료" 탭으로

    private final List<JSONObject> cases = new ArrayList<>();
    private final Map<Integer, Integer> unseen = new HashMap<>();  // 수색 id → 안 본 알림 수
    private CaseAdapter adapter;
    private TabLayout tabs;
    private TextView textStatus, textAlerts;
    private boolean loading;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable autoRefresh = new Runnable() {
        @Override
        public void run() {
            load();
            handler.postDelayed(this, REFRESH_MS);
        }
    };
    private ActivityResultLauncher<String> requestNotification;

    private static class Result {
        JSONObject active, shown;
        JSONArray alerts;
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (!ApiClient.loggedIn(this)) {  // 토큰이 없으면 로그인부터
            startActivity(new Intent(this, LoginActivity.class));
            finish();
            return;
        }
        setContent(R.layout.activity_main, getString(R.string.app_name), false);

        tabs = findViewById(R.id.tabs);
        tabs.addTab(tabs.newTab().setText("진행 중"));
        tabs.addTab(tabs.newTab().setText("종료"));
        tabs.addOnTabSelectedListener(new TabLayout.OnTabSelectedListener() {
            @Override
            public void onTabSelected(TabLayout.Tab tab) {
                cases.clear();
                adapter.notifyDataSetChanged();
                load();
            }

            @Override
            public void onTabUnselected(TabLayout.Tab tab) {
            }

            @Override
            public void onTabReselected(TabLayout.Tab tab) {
            }
        });
        textStatus = findViewById(R.id.text_status);
        textAlerts = findViewById(R.id.text_alerts);
        textAlerts.setOnClickListener(v -> startActivity(new Intent(this, AlertsActivity.class)));

        RecyclerView recycler = findViewById(R.id.recycler);
        recycler.setLayoutManager(new LinearLayoutManager(this));
        adapter = new CaseAdapter();
        recycler.setAdapter(adapter);
        findViewById(R.id.btn_new).setOnClickListener(v -> startActivity(new Intent(this, CreateCaseActivity.class)));

        // 새 목격 알림 권한 (Android 13+). 거부해도 목록·검색은 동작
        requestNotification = registerForActivityResult(new ActivityResultContracts.RequestPermission(), granted -> {
            if (!granted) {
                toast("알림 권한이 없어 새 목격 알림을 표시할 수 없습니다");
            }
        });
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                && ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                && !ApiClient.prefs(this).getBoolean("asked_notification", false)) {
            ApiClient.prefs(this).edit().putBoolean("asked_notification", true).apply();
            requestNotification.launch(Manifest.permission.POST_NOTIFICATIONS);
        }
        selectEndedTab(getIntent());
    }

    /** 수색을 끝낸 화면(이 사람 맞음·수색 종료)에서 호출: 위 화면들을 닫고 메인의 "종료" 탭을 보여 줌 */
    static void showEnded(android.app.Activity a) {
        a.startActivity(new Intent(a, MainActivity.class).putExtra(EXTRA_SHOW_ENDED, true)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP));
        a.finish();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        selectEndedTab(intent);
    }

    private void selectEndedTab(Intent intent) {
        TabLayout.Tab ended = tabs.getTabAt(1);
        if (intent.getBooleanExtra(EXTRA_SHOW_ENDED, false) && ended != null) {
            intent.removeExtra(EXTRA_SHOW_ENDED);
            ended.select();  // → onTabSelected에서 목록을 다시 읽음
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        handler.post(autoRefresh);  // 화면에 있는 동안 10초마다 새로고침 (알림 배지)
    }

    @Override
    protected void onPause() {
        super.onPause();
        handler.removeCallbacks(autoRefresh);
    }

    private boolean closedTab() {
        return tabs.getSelectedTabPosition() == 1;
    }

    private void load() {
        if (loading) {
            return;
        }
        loading = true;
        boolean closed = closedTab();
        ApiClient.async(this, () -> {
            Vocab.ensure(this);
            Result r = new Result();
            r.active = ApiClient.getObject(this, "/api/cases/?status=active&page_size=100");
            r.shown = closed ? ApiClient.getObject(this, "/api/cases/?status=found,closed&page_size=100") : r.active;
            r.alerts = ApiClient.getArray(this, "/api/alerts/");
            return r;
        }, r -> {
            loading = false;
            if (closed != closedTab()) {  // 그 사이 탭이 바뀜
                load();
                return;
            }
            show(r);
        }, e -> {
            loading = false;
            textStatus.setVisibility(View.VISIBLE);
            textStatus.setText(ApiClient.message(e));
        });
    }

    private void show(Result r) {
        cases.clear();
        JSONArray results = r.shown.optJSONArray("results");
        for (int i = 0; results != null && i < results.length(); i++) {
            cases.add(results.optJSONObject(i));
        }
        unseen.clear();
        int total = 0;
        for (int i = 0; i < r.alerts.length(); i++) {
            JSONObject a = r.alerts.optJSONObject(i);
            if (!a.optBoolean("seen")) {
                int id = a.optInt("case_id");
                unseen.put(id, unseen.containsKey(id) ? unseen.get(id) + 1 : 1);
                total++;
            }
        }
        adapter.notifyDataSetChanged();
        textAlerts.setVisibility(total > 0 ? View.VISIBLE : View.GONE);
        textAlerts.setText("새 목격 알림 " + total + "건 — 눌러서 보기");
        if (cases.isEmpty()) {
            textStatus.setVisibility(View.VISIBLE);
            textStatus.setText(closedTab() ? "종료된 수색이 없습니다." : "진행 중인 수색이 없습니다.\n'새 수색'을 눌러 인상착의로 수색을 시작하세요.");
        } else {
            textStatus.setVisibility(View.GONE);
        }
        // 진행 중인 수색이 있으면 백그라운드 알림 폴링 시작, 없으면 중지
        if (r.active.optInt("count") > 0) {
            MonitorService.start(this);
        } else {
            MonitorService.stop(this);
        }
    }

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        getMenuInflater().inflate(R.menu.menu_main, menu);
        return true;
    }

    @Override
    public boolean onOptionsItemSelected(@NonNull MenuItem item) {
        int id = item.getItemId();
        if (id == R.id.action_refresh) {
            load();
        } else if (id == R.id.action_sightings) {
            startActivity(new Intent(this, SightingListActivity.class));
        } else if (id == R.id.action_alerts) {
            startActivity(new Intent(this, AlertsActivity.class));
        } else if (id == R.id.action_logout) {
            MonitorService.stop(this);
            ApiClient.logout(this);
            startActivity(new Intent(this, LoginActivity.class));
            finish();
        } else {
            return super.onOptionsItemSelected(item);
        }
        return true;
    }

    private class CaseAdapter extends RecyclerView.Adapter<CaseAdapter.Holder> {
        class Holder extends RecyclerView.ViewHolder {
            final TextView title, badge, status, query, meta;

            Holder(View v) {
                super(v);
                title = v.findViewById(R.id.text_title);
                badge = v.findViewById(R.id.text_badge);
                status = v.findViewById(R.id.text_status);
                query = v.findViewById(R.id.text_query);
                meta = v.findViewById(R.id.text_meta);
            }
        }

        @NonNull
        @Override
        public Holder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
            return new Holder(LayoutInflater.from(parent.getContext()).inflate(R.layout.item_case, parent, false));
        }

        @Override
        public void onBindViewHolder(@NonNull Holder h, int position) {
            JSONObject c = cases.get(position);
            int id = c.optInt("id");
            String status = ApiClient.str(c, "status");
            h.title.setText(c.optString("title"));
            Integer n = unseen.get(id);
            h.badge.setVisibility(n != null && n > 0 ? View.VISIBLE : View.GONE);
            h.badge.setText("새 알림 " + n);
            h.status.setText(Ui.statusKo(status) + " · " + Ui.embKo(ApiClient.str(c, "emb_status")));
            h.status.setTextColor(ContextCompat.getColor(MainActivity.this,
                    "active".equals(status) ? R.color.primary : "found".equals(status) ? R.color.chip_match : R.color.text_sub));
            h.query.setText(Vocab.describe(c.optJSONObject("query_attrs")));
            StringBuilder meta = new StringBuilder();
            if (ApiClient.has(c, "missing_time")) {
                meta.append("실종 ").append(Ui.minute(ApiClient.str(c, "missing_time"))).append(" · ");
            }
            if (ApiClient.has(c, "last_x")) {
                meta.append("반경 ").append(Math.round(c.optDouble("radius_m"))).append("m · ");
            }
            meta.append("등록 ").append(Ui.minute(ApiClient.str(c, "created_at")));
            h.meta.setText(meta);
            h.itemView.setOnClickListener(v -> startActivity(new Intent(MainActivity.this, CandidatesActivity.class)
                    .putExtra(CandidatesActivity.EXTRA_CASE_ID, id)));
        }

        @Override
        public int getItemCount() {
            return cases.size();
        }
    }
}
