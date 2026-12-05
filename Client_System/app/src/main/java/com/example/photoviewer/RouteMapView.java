package com.example.photoviewer;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RectF;
import android.util.AttributeSet;
import android.view.MotionEvent;
import android.view.View;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 지도 라이브러리 없이 map.png 위에 Canvas로 그리는 지도.
 * 카메라 마커(시야 방향), 수색 반경 원, 시간순 번호·화살표 동선, 마지막 목격 강조.
 * 월드 → 지도 픽셀 (contracts §4.1): px = (x - origin_x) * px_per_m, py = (origin_y - y) * px_per_m
 */
public class RouteMapView extends View {
    public interface OnPickListener {
        void onPick(double x, double y);
    }

    private static class Cam {
        String id;
        double x, y;
        float yaw, fov;
    }

    private static class Pt {
        double x, y;
        String cam;
    }

    static final int COLOR_POINT = 0xFF1565C0;
    static final int COLOR_LAST = 0xFFD50000;

    private Bitmap map;
    private double originX, originY, pxPerM = 1;
    private int mapW, mapH;
    private final List<Cam> cams = new ArrayList<>();
    private final List<Pt> route = new ArrayList<>();
    private boolean hasCircle;
    private double cx, cy, radiusM;
    private OnPickListener pickListener;

    private final float d;  // dp → px
    private final Paint bmpPaint = new Paint(Paint.FILTER_BITMAP_FLAG);
    private final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint line = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint text = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path path = new Path();
    private final RectF rect = new RectF();
    private float scale = 1, offX, offY;

    public RouteMapView(Context context, AttributeSet attrs) {
        super(context, attrs);
        d = getResources().getDisplayMetrics().density;
        line.setStyle(Paint.Style.STROKE);
        line.setStrokeCap(Paint.Cap.ROUND);
        text.setTextAlign(Paint.Align.CENTER);
    }

    /** GET /api/map/ 응답 + 지도 이미지. bmp가 null이면 회색 바탕에 좌표만 그림 */
    public void setMap(Bitmap bmp, JSONObject info) {
        map = bmp;
        cams.clear();
        if (info != null) {
            originX = info.optDouble("origin_x", 0);
            originY = info.optDouble("origin_y", 0);
            pxPerM = info.optDouble("px_per_m", 1);
            mapW = info.optInt("width_px", bmp != null ? bmp.getWidth() : 0);
            mapH = info.optInt("height_px", bmp != null ? bmp.getHeight() : 0);
            JSONArray arr = info.optJSONArray("cameras");
            for (int i = 0; arr != null && i < arr.length(); i++) {
                JSONObject o = arr.optJSONObject(i);
                Cam c = new Cam();
                c.id = o.optString("id");
                c.x = o.optDouble("x");
                c.y = o.optDouble("y");
                c.yaw = (float) o.optDouble("yaw_deg", 0);
                c.fov = (float) o.optDouble("fov_deg", 60);
                cams.add(c);
            }
        }
        requestLayout();
        invalidate();
    }

    /** Route.points (t 오름차순) */
    public void setRoute(JSONArray points) {
        route.clear();
        for (int i = 0; points != null && i < points.length(); i++) {
            JSONObject o = points.optJSONObject(i);
            Pt p = new Pt();
            p.x = o.optDouble("x");
            p.y = o.optDouble("y");
            p.cam = o.optString("camera_id");
            route.add(p);
        }
        invalidate();
    }

    /** 수색 반경 원 (x 또는 y가 null이면 지움) */
    public void setCircle(Double x, Double y, double radius) {
        hasCircle = x != null && y != null;
        if (hasCircle) {
            cx = x;
            cy = y;
        }
        radiusM = radius;
        invalidate();
    }

    /** 수색 생성 화면: 지도를 누르면 그 위치의 월드 좌표를 알려 줌 */
    public void setOnPickListener(OnPickListener l) {
        pickListener = l;
    }

    @Override
    protected void onMeasure(int widthSpec, int heightSpec) {
        int width = MeasureSpec.getSize(widthSpec);
        float ratio = mapW > 0 && mapH > 0 ? (float) mapH / mapW : 0.5f;
        int height = (int) Math.min(width * ratio, width * 1.1f);
        setMeasuredDimension(width, resolveSize(height, heightSpec));
    }

    private float sx(double x) {
        return offX + (float) ((x - originX) * pxPerM) * scale;
    }

    private float sy(double y) {
        return offY + (float) ((originY - y) * pxPerM) * scale;
    }

    @Override
    protected void onDraw(Canvas canvas) {
        canvas.drawColor(0xFFE3E7EB);
        if (mapW <= 0 || mapH <= 0) {
            text.setColor(0xFF5F6B76);
            text.setTextSize(14 * d);
            canvas.drawText("지도 정보 없음", getWidth() / 2f, getHeight() / 2f, text);
            return;
        }
        // 지도를 화면에 맞춰 가운데 배치 (비율 유지)
        scale = Math.min(getWidth() / (float) mapW, getHeight() / (float) mapH);
        offX = (getWidth() - mapW * scale) / 2f;
        offY = (getHeight() - mapH * scale) / 2f;
        if (map != null) {
            rect.set(offX, offY, offX + mapW * scale, offY + mapH * scale);
            canvas.drawBitmap(map, null, rect, bmpPaint);
        }
        drawCircle(canvas);
        drawCameras(canvas);
        drawRoute(canvas);
    }

    private void drawCircle(Canvas canvas) {
        if (!hasCircle) {
            return;
        }
        float x = sx(cx), y = sy(cy);
        float r = (float) (radiusM * pxPerM * scale);
        fill.setStyle(Paint.Style.FILL);
        fill.setColor(0x221E88E5);
        canvas.drawCircle(x, y, r, fill);
        line.setColor(0xCC1E88E5);
        line.setStrokeWidth(2 * d);
        canvas.drawCircle(x, y, r, line);
        // 마지막 위치 표시 (X)
        line.setColor(0xFF0D47A1);
        line.setStrokeWidth(3 * d);
        float k = 6 * d;
        canvas.drawLine(x - k, y - k, x + k, y + k, line);
        canvas.drawLine(x - k, y + k, x + k, y - k, line);
        drawLabel(canvas, "마지막 위치", x, y + 18 * d, 0xFF0D47A1);
    }

    private void drawCameras(Canvas canvas) {
        float wedge = 20 * d;
        for (Cam c : cams) {
            float x = sx(c.x), y = sy(c.y);
            // yaw 0 = 지도 위쪽(+y), 90 = 오른쪽(+x) → Canvas 각도(0 = 오른쪽, 시계 방향)는 yaw - 90
            float ang = c.yaw - 90;
            rect.set(x - wedge, y - wedge, x + wedge, y + wedge);
            fill.setStyle(Paint.Style.FILL);
            fill.setColor(0x40263238);
            canvas.drawArc(rect, ang - c.fov / 2, c.fov, true, fill);
            fill.setColor(0xFF37474F);
            canvas.drawRect(x - 4 * d, y - 4 * d, x + 4 * d, y + 4 * d, fill);
            drawLabel(canvas, c.id, x, y + 28 * d, 0xFF263238);  // 아래쪽 (동선 번호와 겹치지 않게)
        }
    }

    private void drawRoute(Canvas canvas) {
        int n = route.size();
        if (n == 0) {
            return;
        }
        // 같은 카메라를 여러 번 지나면 번호가 겹치지 않게 주변으로 조금씩 옮김
        float[][] pos = new float[n][2];
        Map<String, Integer> visits = new HashMap<>();
        for (int i = 0; i < n; i++) {
            Pt p = route.get(i);
            int k = visits.containsKey(p.cam) ? visits.get(p.cam) : 0;
            visits.put(p.cam, k + 1);
            double a = Math.toRadians(-90 + 60 * (k - 1));
            float r = k == 0 ? 0 : (24 + 10 * ((k - 1) / 6)) * d;
            pos[i][0] = sx(p.x) + (float) Math.cos(a) * r;
            pos[i][1] = sy(p.y) + (float) Math.sin(a) * r;
        }
        float rad = 11 * d;
        // 시간 순서 화살표
        line.setColor(0xDDD84315);
        line.setStrokeWidth(3 * d);
        fill.setStyle(Paint.Style.FILL);
        fill.setColor(0xDDD84315);
        for (int i = 1; i < n; i++) {
            drawArrow(canvas, pos[i - 1][0], pos[i - 1][1], pos[i][0], pos[i][1], rad);
        }
        // 번호 원 (마지막 목격 = 빨강 + 바깥 고리)
        text.setTextSize(12 * d);
        text.setFakeBoldText(true);
        for (int i = 0; i < n; i++) {
            boolean last = i == n - 1;
            int color = last ? COLOR_LAST : COLOR_POINT;
            if (last) {
                line.setColor(COLOR_LAST);
                line.setStrokeWidth(3 * d);
                canvas.drawCircle(pos[i][0], pos[i][1], rad + 5 * d, line);
            }
            fill.setColor(color);
            canvas.drawCircle(pos[i][0], pos[i][1], rad, fill);
            line.setColor(Color.WHITE);
            line.setStrokeWidth(1.5f * d);
            canvas.drawCircle(pos[i][0], pos[i][1], rad, line);
            text.setColor(Color.WHITE);
            canvas.drawText(String.valueOf(i + 1), pos[i][0], pos[i][1] + 4.3f * d, text);
        }
        text.setFakeBoldText(false);
    }

    private void drawArrow(Canvas canvas, float x0, float y0, float x1, float y1, float rad) {
        float dx = x1 - x0, dy = y1 - y0;
        float len = (float) Math.hypot(dx, dy);
        if (len < 2 * rad + 4 * d) {
            return;  // 너무 가까우면 생략
        }
        float ux = dx / len, uy = dy / len;
        float sx0 = x0 + ux * rad, sy0 = y0 + uy * rad;
        float ex = x1 - ux * (rad + 2 * d), ey = y1 - uy * (rad + 2 * d);
        float head = 9 * d;
        canvas.drawLine(sx0, sy0, ex - ux * head * 0.6f, ey - uy * head * 0.6f, line);
        path.reset();
        path.moveTo(ex, ey);
        path.lineTo(ex - ux * head - uy * head * 0.55f, ey - uy * head + ux * head * 0.55f);
        path.lineTo(ex - ux * head + uy * head * 0.55f, ey - uy * head - ux * head * 0.55f);
        path.close();
        canvas.drawPath(path, fill);
    }

    // 흰 테두리 글자 (지도 위에서 잘 보이게)
    private void drawLabel(Canvas canvas, String s, float x, float y, int color) {
        text.setTextSize(10 * d);
        text.setStyle(Paint.Style.STROKE);
        text.setStrokeWidth(3 * d);
        text.setColor(Color.WHITE);
        canvas.drawText(s, x, y, text);
        text.setStyle(Paint.Style.FILL);
        text.setColor(color);
        canvas.drawText(s, x, y, text);
    }

    @Override
    public boolean onTouchEvent(MotionEvent e) {
        if (pickListener == null || mapW <= 0) {
            return super.onTouchEvent(e);
        }
        if (e.getAction() == MotionEvent.ACTION_DOWN) {
            return true;
        }
        if (e.getAction() == MotionEvent.ACTION_UP) {
            float px = (e.getX() - offX) / scale, py = (e.getY() - offY) / scale;
            if (px >= 0 && py >= 0 && px <= mapW && py <= mapH) {
                pickListener.onPick(px / pxPerM + originX, originY - py / pxPerM);
            }
            performClick();
            return true;
        }
        return super.onTouchEvent(e);
    }

    @Override
    public boolean performClick() {
        return super.performClick();
    }
}
