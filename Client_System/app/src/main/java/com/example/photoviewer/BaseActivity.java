package com.example.photoviewer;

import android.graphics.Color;
import android.net.Uri;
import android.view.View;
import android.widget.Toast;

import androidx.activity.EdgeToEdge;
import androidx.activity.SystemBarStyle;
import androidx.appcompat.app.ActionBar;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;

import com.google.android.material.appbar.MaterialToolbar;

/** 모든 화면 공용: 상단 바, edge-to-edge 여백(상태 표시줄·내비게이션 바·키보드), 뒤로 가기 */
public abstract class BaseActivity extends AppCompatActivity {

    protected void setContent(int layoutId, CharSequence title, boolean up) {
        // 상단 바가 진한 파랑이라 상태 표시줄 아이콘은 흰색
        EdgeToEdge.enable(this, SystemBarStyle.dark(Color.TRANSPARENT),
                SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT));
        setContentView(layoutId);
        MaterialToolbar toolbar = findViewById(R.id.toolbar);
        setSupportActionBar(toolbar);
        ActionBar bar = getSupportActionBar();
        if (bar != null) {
            bar.setTitle(title);
            bar.setDisplayHomeAsUpEnabled(up);
            if (ApiClient.loggedIn(this)) {
                bar.setSubtitle(accountLine());
            }
        }
        View root = findViewById(R.id.main);
        View appBar = findViewById(R.id.app_bar);
        ViewCompat.setOnApplyWindowInsetsListener(root, (v, insets) -> {
            Insets sys = insets.getInsets(WindowInsetsCompat.Type.systemBars() | WindowInsetsCompat.Type.displayCutout());
            Insets ime = insets.getInsets(WindowInsetsCompat.Type.ime());
            v.setPadding(sys.left, 0, sys.right, Math.max(sys.bottom, ime.bottom));
            if (appBar != null) {
                appBar.setPadding(0, sys.top, 0, 0);
            }
            return WindowInsetsCompat.CONSUMED;
        });
    }

    /** 상단 바 부제목: 로그인 계정과 서버 (모든 화면 공통) */
    protected String accountLine() {
        return ApiClient.username(this) + " · 서버 " + Uri.parse(ApiClient.serverUrl(this)).getAuthority();
    }

    protected void setTitleText(CharSequence title) {
        if (getSupportActionBar() != null) {
            getSupportActionBar().setTitle(title);
        }
    }

    protected void toast(CharSequence msg) {
        Toast.makeText(this, msg, Toast.LENGTH_LONG).show();
    }

    @Override
    public boolean onSupportNavigateUp() {
        finish();
        return true;
    }
}
