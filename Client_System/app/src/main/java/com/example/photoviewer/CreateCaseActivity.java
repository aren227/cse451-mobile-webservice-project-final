package com.example.photoviewer;

import android.app.DatePickerDialog;
import android.app.TimePickerDialog;
import android.content.Intent;
import android.graphics.Bitmap;
import android.os.Bundle;
import android.view.View;
import android.widget.AdapterView;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.Spinner;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Calendar;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TimeZone;

/**
 * 2. 수색 생성 폼: 인상착의 9개·실종 시각·마지막 장소·반경 → [검색](POST /api/cases/) → 바로 후보 화면.
 * 에지가 검색어 임베딩을 보내기 전까지의 "대기" 표시와 자동 새로고침은 후보 화면이 맡는다.
 * 앱은 세로 고정이라 화면 회전으로 폼이 다시 만들어지지 않는다 (AndroidManifest).
 */
public class CreateCaseActivity extends BaseActivity {
    private static final TimeZone KST = TimeZone.getTimeZone("Asia/Seoul");

    private EditText editTitle;
    private TextView textPoint, textRadius;
    private Button btnDate, btnTime, btnSearch;
    private Spinner spinnerPlace;
    private SeekBar seekRadius;
    private RouteMapView mapView;
    private LinearLayout attrContainer;

    private final Map<String, Spinner> attrSpinners = new HashMap<>();
    private final Map<String, List<String>> attrValues = new HashMap<>();  // 0번 = null(미지정)
    private final List<String> placeLabels = new ArrayList<>();
    private final List<double[]> placeXY = new ArrayList<>();               // 0번 = 지도에서 지정
    private Calendar missing;                                               // null = 미지정
    private Double pointX, pointY;

    private static class Init {
        JSONArray places, cameras;
        JSONObject map;
        Bitmap mapBitmap;
    }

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
        textPoint = findViewById(R.id.text_point);
        textRadius = findViewById(R.id.text_radius);
        btnDate = findViewById(R.id.btn_date);
        btnTime = findViewById(R.id.btn_time);
        btnSearch = findViewById(R.id.btn_search);
        spinnerPlace = findViewById(R.id.spinner_place);
        seekRadius = findViewById(R.id.seek_radius);
        mapView = findViewById(R.id.map_pick);
        attrContainer = findViewById(R.id.attr_container);

        btnDate.setOnClickListener(v -> pickDate());
        btnTime.setOnClickListener(v -> pickTime());
        findViewById(R.id.btn_clear_time).setOnClickListener(v -> {
            missing = null;
            updateTime();
        });
        findViewById(R.id.btn_clear_point).setOnClickListener(v -> {
            spinnerPlace.setSelection(0);
            setPoint(null, null);
        });
        seekRadius.setProgress(30);  // 300 m
        seekRadius.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar s, int progress, boolean fromUser) {
                updatePoint();
            }

            @Override
            public void onStartTrackingTouch(SeekBar s) {
            }

            @Override
            public void onStopTrackingTouch(SeekBar s) {
            }
        });
        mapView.setOnPickListener((x, y) -> {
            spinnerPlace.setSelection(0);  // 직접 지정
            setPoint(x, y);
        });
        btnSearch.setOnClickListener(v -> submit());
        updateTime();
        updatePoint();
        loadInitial();
    }

    private int radius() {
        return Math.max(1, seekRadius.getProgress()) * 10;  // 최소 10 m (0 m면 후보가 없을 수 있음)
    }

    // 어휘·장소·카메라·지도 불러오기
    private void loadInitial() {
        btnSearch.setEnabled(false);
        ApiClient.async(this, () -> {
            Vocab.ensure(this);
            Init r = new Init();
            r.places = ApiClient.getArray(this, "/api/places/");
            r.map = ApiClient.map(this);
            if (r.map != null) {
                r.cameras = r.map.optJSONArray("cameras");
                r.mapBitmap = ApiClient.loadBitmap(this, r.map.getString("image_url"), 2048);
            } else {
                r.cameras = ApiClient.getArray(this, "/api/cameras/");
            }
            return r;
        }, r -> {
            buildAttrSpinners();
            placeLabels.clear();
            placeXY.clear();
            placeLabels.add("지도에서 직접 지정 / 미지정");
            placeXY.add(null);
            for (int i = 0; i < r.places.length(); i++) {
                JSONObject p = r.places.optJSONObject(i);
                placeLabels.add("장소: " + p.optString("name"));
                placeXY.add(new double[]{p.optDouble("x"), p.optDouble("y")});
            }
            for (int i = 0; r.cameras != null && i < r.cameras.length(); i++) {
                JSONObject c = r.cameras.optJSONObject(i);
                placeLabels.add("카메라: " + c.optString("name") + " (" + c.optString("id") + ")");
                placeXY.add(new double[]{c.optDouble("x"), c.optDouble("y")});
            }
            ArrayAdapter<String> adapter = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item, placeLabels);
            adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
            spinnerPlace.setAdapter(adapter);
            spinnerPlace.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
                @Override
                public void onItemSelected(AdapterView<?> parent, View view, int position, long id) {
                    double[] xy = placeXY.get(position);
                    if (xy != null) {  // 0번(직접 지정)은 지금 위치 유지
                        setPoint(xy[0], xy[1]);
                    }
                }

                @Override
                public void onNothingSelected(AdapterView<?> parent) {
                }
            });
            if (r.map != null) {
                mapView.setMap(r.mapBitmap, r.map);
            } else {
                mapView.setVisibility(View.GONE);
            }
            updatePoint();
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

    // ---------------------------------------------------------------- 시각·장소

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

    private void setPoint(Double x, Double y) {
        pointX = x;
        pointY = y;
        updatePoint();
    }

    private void updatePoint() {
        textRadius.setText(radius() + " m");
        mapView.setCircle(pointX, pointY, radius());
        if (pointX == null) {
            textPoint.setText("마지막 위치 미지정 (지도를 눌러 지정) — 위치 필터 없이 검색");
        } else {
            textPoint.setText(String.format(Locale.US, "마지막 위치 x=%.1f, y=%.1f m", pointX, pointY));
        }
    }

    // ---------------------------------------------------------------- 검색

    private void submit() {
        try {
            JSONObject attrs = new JSONObject();
            int specified = 0;
            for (String f : Vocab.FIELDS) {
                String v = getAttr(f);
                attrs.put(f, v == null ? JSONObject.NULL : v);
                if (v != null) {
                    specified++;
                }
            }
            if (specified == 0) {
                toast("인상착의를 하나 이상 지정하세요");
                return;
            }
            JSONObject body = new JSONObject();
            String title = editTitle.getText().toString().trim();
            if (!title.isEmpty()) {
                body.put("title", title);
            }
            body.put("query_attrs", attrs);
            if (missing != null) {
                body.put("missing_time", missingIso());
            }
            if (pointX != null) {
                body.put("last_x", pointX);
                body.put("last_y", pointY);
            }
            body.put("radius_m", radius());
            btnSearch.setEnabled(false);  // 응답 전 두 번 눌러 수색이 두 개 생기지 않게
            ApiClient.async(this, () -> ApiClient.post(this, "/api/cases/", body), c -> {
                MonitorService.start(this);  // 새 목격 알림 폴링
                // 결과(또는 "임베딩 대기")는 후보 화면이 보여 주고 스스로 새로고침함
                startActivity(new Intent(this, CandidatesActivity.class)
                        .putExtra(CandidatesActivity.EXTRA_CASE_ID, c.optInt("id")));
                finish();
            }, e -> {
                btnSearch.setEnabled(true);
                toast(ApiClient.message(e));
            });
        } catch (org.json.JSONException e) {
            toast(e.toString());
        }
    }
}
