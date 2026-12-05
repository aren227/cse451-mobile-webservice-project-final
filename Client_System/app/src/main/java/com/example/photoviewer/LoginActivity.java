package com.example.photoviewer;

import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ProgressBar;
import android.widget.TextView;

import org.json.JSONObject;

import java.util.Arrays;
import java.util.List;

/** 0. 로그인/설정: 서버 주소 + 아이디·비밀번호 → 토큰 발급 → 역할(searcher/admin) 확인 → 저장 */
public class LoginActivity extends BaseActivity {
    // 평문 http를 허용하는 로컬 주소 (res/xml/network_security_config.xml)
    private static final List<String> LOCAL_HOSTS = Arrays.asList("10.0.2.2", "localhost", "127.0.0.1");

    private EditText editServer, editUsername, editPassword;
    private Button btnLogin;
    private ProgressBar progress;
    private TextView textStatus;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContent(R.layout.activity_login, "로그인 · 서버 설정", false);
        editServer = findViewById(R.id.edit_server);
        editUsername = findViewById(R.id.edit_username);
        editPassword = findViewById(R.id.edit_password);
        btnLogin = findViewById(R.id.btn_login);
        progress = findViewById(R.id.progress);
        textStatus = findViewById(R.id.text_status);

        editServer.setText(ApiClient.serverUrl(this));
        editUsername.setText(ApiClient.username(this));
        // 로컬 ↔ 클라우드 서버 전환 (중간 프로젝트와 같은 방식)
        findViewById(R.id.btn_local).setOnClickListener(v -> editServer.setText(ApiClient.LOCAL_URL));
        findViewById(R.id.btn_pa).setOnClickListener(v -> editServer.setText(ApiClient.PA_URL));
        btnLogin.setOnClickListener(v -> login());
    }

    private void login() {
        String server = ApiClient.trimSlash(editServer.getText().toString());
        String username = editUsername.getText().toString().trim();
        String password = editPassword.getText().toString();
        if (!server.startsWith("http://") && !server.startsWith("https://")) {
            textStatus.setText("서버 주소는 http:// 또는 https://로 시작해야 합니다");
            return;
        }
        String host = Uri.parse(server).getHost();
        if (server.startsWith("http://") && !LOCAL_HOSTS.contains(host)) {  // network_security_config와 같은 목록
            textStatus.setText("http(평문)는 로컬 서버(10.0.2.2·localhost·127.0.0.1)만 됩니다. https 주소를 쓰세요");
            return;
        }
        if (username.isEmpty() || password.isEmpty()) {
            textStatus.setText("아이디와 비밀번호를 입력하세요");
            return;
        }
        setBusy(true);
        ApiClient.async(this, () -> {
            JSONObject body = new JSONObject().put("username", username).put("password", password);
            String token = new JSONObject(ApiClient.send(server + "/api-token-auth/", "POST", body, null)).getString("token");
            JSONObject me = new JSONObject(ApiClient.send(server + "/api/me/", "GET", null, token));
            return new String[]{token, ApiClient.str(me, "role")};
        }, r -> {
            setBusy(false);
            String role = r[1];
            if (!"searcher".equals(role) && !"admin".equals(role)) {
                textStatus.setText("수색자(searcher) 또는 관리자 계정만 사용할 수 있습니다 (이 계정: " + role + ")");
                return;
            }
            ApiClient.saveLogin(this, server, r[0], username, role);
            startActivity(new Intent(this, MainActivity.class)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK));
            finish();
        }, e -> {
            setBusy(false);
            if (e instanceof ApiClient.ApiException && ((ApiClient.ApiException) e).code == 400) {
                textStatus.setText("아이디 또는 비밀번호가 올바르지 않습니다");
            } else {
                textStatus.setText(ApiClient.message(e));
            }
        });
    }

    private void setBusy(boolean busy) {
        btnLogin.setEnabled(!busy);
        progress.setVisibility(busy ? View.VISIBLE : View.GONE);
        if (busy) {
            textStatus.setText("");
        }
    }
}
