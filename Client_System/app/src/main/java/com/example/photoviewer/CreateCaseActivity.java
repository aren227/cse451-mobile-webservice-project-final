package com.example.photoviewer;

import android.app.DatePickerDialog;
import android.app.TimePickerDialog;
import android.content.Intent;
import android.os.Bundle;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.Spinner;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.Calendar;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TimeZone;

/**
 * 2. 수색 생성 폼: 인상착의 9개·실종 시각 → [검색](POST /api/cases/) → 바로 후보 화면.
 * 서버가 만들면서 바로 순위를 매기므로 기다릴 것이 없다 (새 목격 반영은 후보 화면의 자동 새로고침).
 * 앱은 세로 고정이라 화면 회전으로 폼이 다시 만들어지지 않는다 (AndroidManifest).
 */
public class CreateCaseActivity extends BaseActivity {
    private static final TimeZone KST = TimeZone.getTimeZone("Asia/Seoul");

    private EditText editTitle;
    private Button btnDate, btnTime, btnSearch;
    private LinearLayout attrContainer;

    private final Map<String, Spinner> attrSpinners = new HashMap<>();
    private final Map<String, List<String>> attrValues = new HashMap<>();  // 0번 = null(미지정)
    private Calendar missing;                                               // null = 미지정

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (!ApiClient.loggedIn(this)) {
            startActivity(new Intent(this, LoginActivity.class));
            finish();
            return;
        }
        setContent(R.layout.activity_create_case, "새 수색", true);
        editTitle = findViewById(R.id.edit_title);
        btnDate = findViewById(R.id.btn_date);
        btnTime = findViewById(R.id.btn_time);
        btnSearch = findViewById(R.id.btn_search);
        attrContainer = findViewById(R.id.attr_container);

        btnDate.setOnClickListener(v -> pickDate());
        btnTime.setOnClickListener(v -> pickTime());
        findViewById(R.id.btn_clear_time).setOnClickListener(v -> {
            missing = null;
            updateTime();
        });
        btnSearch.setOnClickListener(v -> submit());
        updateTime();
        loadInitial();
    }

    // 어휘 불러오기 (속성 스피너)
    private void loadInitial() {
        btnSearch.setEnabled(false);
        ApiClient.async(this, () -> Vocab.ensure(this), v -> {
            buildAttrSpinners();
            btnSearch.setEnabled(true);
        }, e -> {
            toast(ApiClient.message(e));
            buildAttrSpinners();
            btnSearch.setEnabled(Vocab.values("gender").size() > 0);
        });
    }

    // 속성 9개: [필드 이름 | 스피너(미지정 + 어휘 값)]
    private void buildAttrSpinners() {
        attrContainer.removeAllViews();
        attrSpinners.clear();
        attrValues.clear();
        for (String f : Vocab.FIELDS) {
            List<String> values = new ArrayList<>();
            List<String> labels = new ArrayList<>();
            values.add(null);
            labels.add("미지정");
            for (String v : Vocab.values(f)) {
                values.add(v);
                labels.add(Vocab.valueKo(f, v));
            }
            LinearLayout row = new LinearLayout(this);
            row.setOrientation(LinearLayout.HORIZONTAL);
            row.setGravity(android.view.Gravity.CENTER_VERTICAL);
            TextView label = new TextView(this);
            label.setText(Vocab.fieldKo(f));
            label.setTextSize(14);
            row.addView(label, new LinearLayout.LayoutParams(Ui.dp(this, 84), LinearLayout.LayoutParams.WRAP_CONTENT));
            Spinner spinner = new Spinner(this);
            ArrayAdapter<String> adapter = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item, labels);
            adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
            spinner.setAdapter(adapter);
            row.addView(spinner, new LinearLayout.LayoutParams(0, Ui.dp(this, 44), 1));
            attrContainer.addView(row);
            attrSpinners.put(f, spinner);
            attrValues.put(f, values);
        }
    }

    private String getAttr(String field) {
        Spinner s = attrSpinners.get(field);
        List<String> values = attrValues.get(field);
        return s == null || values == null ? null : values.get(s.getSelectedItemPosition());
    }

    // ---------------------------------------------------------------- 실종 시각

    private Calendar nowKst() {
        return Calendar.getInstance(KST);
    }

    private void pickDate() {
        Calendar c = missing != null ? missing : nowKst();
        new DatePickerDialog(this, (view, y, m, day) -> {
            if (missing == null) {
                missing = nowKst();
            }
            missing.set(y, m, day);
            updateTime();
        }, c.get(Calendar.YEAR), c.get(Calendar.MONTH), c.get(Calendar.DAY_OF_MONTH)).show();
    }

    private void pickTime() {
        Calendar c = missing != null ? missing : nowKst();
        new TimePickerDialog(this, (view, h, min) -> {
            if (missing == null) {
                missing = nowKst();
            }
            missing.set(Calendar.HOUR_OF_DAY, h);
            missing.set(Calendar.MINUTE, min);
            missing.set(Calendar.SECOND, 0);
            updateTime();
        }, c.get(Calendar.HOUR_OF_DAY), c.get(Calendar.MINUTE), true).show();
    }

    private void updateTime() {
        if (missing == null) {
            btnDate.setText("날짜 (미지정)");
            btnTime.setText("시각");
        } else {
            btnDate.setText(String.format(Locale.US, "%04d-%02d-%02d", missing.get(Calendar.YEAR),
                    missing.get(Calendar.MONTH) + 1, missing.get(Calendar.DAY_OF_MONTH)));
            btnTime.setText(String.format(Locale.US, "%02d:%02d", missing.get(Calendar.HOUR_OF_DAY), missing.get(Calendar.MINUTE)));
        }
    }

    private String missingIso() {
        return String.format(Locale.US, "%04d-%02d-%02dT%02d:%02d:00+09:00", missing.get(Calendar.YEAR),
                missing.get(Calendar.MONTH) + 1, missing.get(Calendar.DAY_OF_MONTH),
                missing.get(Calendar.HOUR_OF_DAY), missing.get(Calendar.MINUTE));
    }

    // ---------------------------------------------------------------- 검색

    private void submit() {
        Map<String, String> attrs = new LinkedHashMap<>();  // 필드 순서 그대로, 미지정 = null
        int specified = 0;
        for (String f : Vocab.FIELDS) {
            String v = getAttr(f);
            attrs.put(f, v);
            if (v != null) {
                specified++;
            }
        }
        if (specified == 0) {
            toast("인상착의를 하나 이상 지정하세요");
            return;
        }
        String title = editTitle.getText().toString().trim();
        String missingTime = missing != null ? missingIso() : null;
        btnSearch.setEnabled(false);  // 응답 전 두 번 눌러 수색이 두 개 생기지 않게
        ApiClient.async(this, () -> ApiClient.createCase(this, title, attrs, missingTime), c -> {
            MonitorService.start(this);  // 새 목격 알림 폴링
            // 순위는 이미 나와 있음. 후보 화면이 다시 읽어 보여 주고, 진행 중이면 스스로 새로고침함
            startActivity(new Intent(this, CandidatesActivity.class)
                    .putExtra(CandidatesActivity.EXTRA_CASE_ID, c.id));
            finish();
        }, e -> {
            btnSearch.setEnabled(true);
            toast(ApiClient.message(e));
        });
    }
}
