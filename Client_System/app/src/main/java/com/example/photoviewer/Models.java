package com.example.photoviewer;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.function.Function;

/**
 * 서버 응답 JSON → 화면이 쓰는 자바 객체 (contracts §5.2). JSON 키 이름은 이 파일에만 둔다.
 * 화면이 쓰는 필드만 옮기고, 값이 없을 때의 기본값은 org.json의 opt… 그대로:
 * 정수 = 0, 실수 = NaN, true/false = false, 객체 = null, 배열 = 빈 목록,
 * 문자열 = null(시각·주소처럼 없을 수 있는 값) 또는 ""(이름·id처럼 항상 오는 값).
 */
final class Models {
    private Models() {
    }

    /** GET /api/me/ */
    static final class Me {
        final String role;  // searcher / admin / device, 그룹이 없으면 null

        private Me(JSONObject o) {
            role = str(o, "role");
        }

        static Me from(JSONObject o) {
            return o == null ? null : new Me(o);
        }
    }

    /** Camera. 목격 기록 안에서는 id·name·x·y만 옴 (yaw·fov는 기본값) */
    static final class Camera {
        final String id, name;         // id = 카메라 코드 (cam03)
        final double x, y;             // 월드 좌표 (m)
        final double yawDeg, fovDeg;   // 시야 방향·각도, 없으면 0도·60도로 그림

        private Camera(JSONObject o) {
            id = o.optString("id");
            name = o.optString("name");
            x = o.optDouble("x");
            y = o.optDouble("y");
            yawDeg = o.optDouble("yaw_deg", 0);
            fovDeg = o.optDouble("fov_deg", 60);
        }

        static Camera from(JSONObject o) {
            return o == null ? null : new Camera(o);
        }

        static List<Camera> list(JSONArray a) {
            return listOf(a, Camera::from);
        }
    }

    /** Sighting (목격 기록 = 에지가 올린 트랙 하나) */
    static final class Sighting {
        final int id;
        final Camera camera;                   // 없으면 null
        final String edgeId, trackId;
        final String tStart, tEnd, tBest;      // ISO 시각 (KST), 없으면 null
        final Map<String, String> attributes;  // VLM 인상착의 (필드 → 값), 없으면 null
        final String descriptionKo, sentenceEn;
        final List<String> yoloItems;          // 사람과 겹친 YOLO 물체
        final Double quality;                  // 베스트샷 점수 0~1, 없으면 null ("-"로 표시)
        final String imageUrl, frameImageUrl;  // 크롭·전체 프레임 (토큰이 필요한 서버 주소)
        private final JSONObject json;         // 받은 원본: 상세 화면 Intent로 그대로 넘김

        private Sighting(JSONObject o) {
            id = o.optInt("id");
            camera = Camera.from(o.optJSONObject("camera"));
            edgeId = o.optString("edge_id");
            trackId = o.optString("track_id");
            tStart = str(o, "t_start");
            tEnd = str(o, "t_end");
            tBest = str(o, "t_best");
            attributes = strMap(o.optJSONObject("attributes"));
            descriptionKo = str(o, "description_ko");
            sentenceEn = str(o, "sentence_en");
            yoloItems = strList(o.optJSONArray("yolo_items"));
            quality = o.isNull("quality") ? null : o.optDouble("quality");
            imageUrl = str(o, "image_url");
            frameImageUrl = str(o, "frame_image_url");
            json = o;
        }

        static Sighting from(JSONObject o) {
            return o == null ? null : new Sighting(o);
        }

        /** 상세 화면 Intent에서 받은 JSON 문자열 → Sighting (읽지 못하면 null) */
        static Sighting parse(String json) {
            try {
                return from(new JSONObject(json));
            } catch (JSONException e) {
                return null;
            }
        }

        /** 상세 화면 Intent에 넘길 JSON 문자열 (받은 그대로, parse로 다시 읽음) */
        String toJson() {
            return json.toString();
        }
    }

    /** Case (수색). 목록(GET /api/cases/)에는 candidates가 없음 → 빈 목록 */
    static final class SearchCase {
        final int id;
        final String title;
        final String status;                   // active / found / closed
        final String embStatus;                // pending / ready
        final Map<String, String> queryAttrs;  // 찾는 사람 인상착의 (미지정 필드는 null)
        final String missingTime, createdAt;   // 실종 시각은 없으면 null
        final List<Candidate> candidates;      // 순위순

        private SearchCase(JSONObject o) {
            id = o.optInt("id");
            title = o.optString("title");
            status = str(o, "status");
            embStatus = str(o, "emb_status");
            queryAttrs = strMap(o.optJSONObject("query_attrs"));
            missingTime = str(o, "missing_time");
            createdAt = str(o, "created_at");
            candidates = listOf(o.optJSONArray("candidates"), Candidate::from);
        }

        static SearchCase from(JSONObject o) {
            return o == null ? null : new SearchCase(o);
        }
    }

    /** Candidate (후보 = 같은 사람으로 묶은 목격 기록들) */
    static final class Candidate {
        final int id, rank, numSightings;
        final double score, attrScore, embScore;   // 0~1
        final Map<String, String> matchedAttrs;    // 필드 → match / partial / mismatch / unknown (검색어에 지정한 필드만)
        final Sighting repSighting, lastSighting;  // 대표 목격·마지막 목격, 없으면 null
        final boolean confirmed;                   // "이 사람 맞음"으로 고른 후보

        private Candidate(JSONObject o) {
            id = o.optInt("id");
            rank = o.optInt("rank");
            numSightings = o.optInt("num_sightings");
            score = o.optDouble("score");
            attrScore = o.optDouble("attr_score");
            embScore = o.optDouble("emb_score");
            matchedAttrs = strMap(o.optJSONObject("matched_attrs"));
            repSighting = Sighting.from(o.optJSONObject("rep_sighting"));
            lastSighting = Sighting.from(o.optJSONObject("last_sighting"));
            confirmed = o.optBoolean("confirmed");
        }

        static Candidate from(JSONObject o) {
            return o == null ? null : new Candidate(o);
        }
    }

    /** GET /api/candidates/{id}/route/ (contracts §5.5) */
    static final class Route {
        final List<RoutePoint> points;  // 시간순

        private Route(JSONObject o) {
            points = listOf(o.optJSONArray("points"), RoutePoint::from);
        }

        static Route from(JSONObject o) {
            return o == null ? null : new Route(o);
        }
    }

    /** 동선의 점 하나 = 목격 기록 하나 (카메라 위치에 찍음) */
    static final class RoutePoint {
        final String cameraId;
        final double x, y;        // 카메라 월드 좌표
        final Sighting sighting;  // 서버는 항상 주지만 없으면 null

        private RoutePoint(JSONObject o) {
            cameraId = o.optString("camera_id");
            x = o.optDouble("x");
            y = o.optDouble("y");
            sighting = Sighting.from(o.optJSONObject("sighting"));
        }

        static RoutePoint from(JSONObject o) {
            return o == null ? null : new RoutePoint(o);
        }
    }

    /** Alert (진행 중인 수색의 새 목격 알림) */
    static final class Alert {
        final int id, caseId;
        final Integer candidateId;  // 이 기록이 들어간 후보 ("다시 검색"으로 빠졌으면 null)
        final String caseTitle;
        final double score;
        final Sighting sighting;  // 서버는 항상 주지만 없으면 null
        final boolean seen;

        private Alert(JSONObject o) {
            id = o.optInt("id");
            caseId = o.optInt("case_id");
            candidateId = o.isNull("candidate_id") ? null : o.optInt("candidate_id");
            caseTitle = o.optString("case_title");
            score = o.optDouble("score");
            sighting = Sighting.from(o.optJSONObject("sighting"));
            seen = o.optBoolean("seen");
        }

        static Alert from(JSONObject o) {
            return o == null ? null : new Alert(o);
        }

        static List<Alert> list(JSONArray a) {
            return listOf(a, Alert::from);
        }
    }

    /** GET /api/map/ (지도 이미지 + 월드 → 픽셀 변환값 + 카메라) */
    static final class MapInfo {
        final String imageUrl;
        final double originX, originY, pxPerM;
        final Integer widthPx, heightPx;  // 없으면 null → 지도 이미지 크기를 씀
        final List<Camera> cameras;

        private MapInfo(JSONObject o) throws JSONException {
            imageUrl = o.getString("image_url");  // 지도 이미지는 필수 (없으면 응답 형식 오류)
            originX = o.optDouble("origin_x", 0);
            originY = o.optDouble("origin_y", 0);
            pxPerM = o.optDouble("px_per_m", 1);
            widthPx = o.isNull("width_px") ? null : o.optInt("width_px");
            heightPx = o.isNull("height_px") ? null : o.optInt("height_px");
            cameras = Camera.list(o.optJSONArray("cameras"));
        }

        static MapInfo from(JSONObject o) throws JSONException {
            return o == null ? null : new MapInfo(o);
        }
    }

    /** DRF 페이지네이션 응답 {"count", "next", "results"} */
    static final class Page<T> {
        final int count;      // 전체 개수
        final String next;    // 다음 페이지 주소, 마지막 페이지면 null
        final List<T> items;  // 이 페이지의 results

        private Page(JSONObject o, Function<JSONObject, T> item) {
            count = o.optInt("count");
            next = str(o, "next");
            items = listOf(o.optJSONArray("results"), item);
        }

        /** item = results 원소 하나를 모델로 바꾸는 함수 (예: Sighting::from) */
        static <T> Page<T> from(JSONObject o, Function<JSONObject, T> item) {
            return new Page<>(o, item);
        }
    }

    // ---------------------------------------------------------------- JSON 읽기 도우미

    /** 문자열 값. 없거나 JSON null이면 null (org.json의 optString은 null을 "null" 문자열로 주므로 직접 처리) */
    private static String str(JSONObject o, String key) {
        return o.isNull(key) ? null : o.optString(key, null);
    }

    /** {"gender": "male", "hat": null, …} → Map (JSON null 값은 null). 객체가 없으면 null */
    private static Map<String, String> strMap(JSONObject o) {
        if (o == null) {
            return null;
        }
        Map<String, String> m = new HashMap<>();
        Iterator<String> keys = o.keys();
        while (keys.hasNext()) {
            String k = keys.next();
            m.put(k, str(o, k));
        }
        return m;
    }

    /** 객체 배열 → 목록 (원소마다 from으로 바꿈). 배열이 없으면 빈 목록 */
    private static <T> List<T> listOf(JSONArray a, Function<JSONObject, T> from) {
        List<T> out = new ArrayList<>();
        for (int i = 0; a != null && i < a.length(); i++) {
            out.add(from.apply(a.optJSONObject(i)));
        }
        return out;
    }

    /** 문자열 배열 → 목록. 배열이 없으면 빈 목록 */
    private static List<String> strList(JSONArray a) {
        List<String> out = new ArrayList<>();
        for (int i = 0; a != null && i < a.length(); i++) {
            out.add(String.valueOf(a.opt(i)));
        }
        return out;
    }
}
