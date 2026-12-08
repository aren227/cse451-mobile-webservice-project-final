package com.example.photoviewer;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Color;

import androidx.core.content.ContextCompat;

import com.google.android.material.chip.Chip;
import com.google.android.material.chip.ChipGroup;

import java.util.Map;

/** 화면 공용: 시각·점수 표시, 속성 칩 */
final class Ui {
    private Ui() {
    }

    static int dp(Context c, float v) {
        return Math.round(v * c.getResources().getDisplayMetrics().density);
    }

    /** "2026-12-05T14:03:12.400+09:00" → "12/05 14:03:12" (서버는 항상 KST로 줌) */
    static String time(String iso) {
        if (iso == null || iso.length() < 19) {
            return iso == null ? "-" : iso;
        }
        return iso.substring(5, 7) + "/" + iso.substring(8, 10) + " " + iso.substring(11, 19);
    }

    /** "…T14:03:12.400+09:00" → "14:03:12" */
    static String clock(String iso) {
        if (iso == null || iso.length() < 19) {
            return iso == null ? "-" : iso;
        }
        return iso.substring(11, 19);
    }

    /** "…T14:00:00…" → "12/05 14:00" */
    static String minute(String iso) {
        if (iso == null || iso.length() < 16) {
            return iso == null ? "-" : iso;
        }
        return iso.substring(5, 7) + "/" + iso.substring(8, 10) + " " + iso.substring(11, 16);
    }

    static String pct(double v) {
        return Math.round(v * 100) + "%";
    }

    static String statusKo(String status) {
        if ("active".equals(status)) {
            return "진행 중";
        }
        if ("found".equals(status)) {
            return "발견";
        }
        if ("closed".equals(status)) {
            return "종료";
        }
        return String.valueOf(status);
    }

    /** 수색 상태 글자색: 진행 중 = 파랑, 발견 = 초록, 종료 = 회색 (목록·후보 화면 공용) */
    static int statusColor(Context c, String status) {
        return ContextCompat.getColor(c, "active".equals(status) ? R.color.primary
                : "found".equals(status) ? R.color.chip_match : R.color.text_sub);
    }

    /**
     * matched_attrs → 칩 (검색어 칩 순서). 찾는 값은 화면 위에 이미 나오므로 칩에는 목격 값만 쓴다.
     * 일치 = 초록 테두리, 불일치 = 빨간 테두리(목격 값), 알 수 없음 = 빨간 테두리("항목 ?", 점수에서도 안 맞음)
     */
    static void bindAttrChips(ChipGroup group, Map<String, String> query, Map<String, String> matched,
                              Map<String, String> seen) {
        group.removeAllViews();
        if (matched == null) {
            return;
        }
        for (String f : Vocab.FIELDS) {
            String state = matched.get(f);
            if (state == null) {
                continue;  // 검색어에 지정되지 않은 필드
            }
            String seenValue = seen == null ? null : seen.get(f);
            String label;
            if ("match".equals(state)) {
                label = Vocab.chipLabel(f, query == null ? null : query.get(f));
            } else if ("mismatch".equals(state) && seenValue != null) {
                label = Vocab.chipLabel(f, seenValue);
            } else {
                label = Vocab.fieldKo(f) + " ?";
            }
            addChip(group, label, "match".equals(state));
        }
    }

    static void addChip(ChipGroup group, String label, boolean match) {
        Context c = group.getContext();
        Chip chip = new Chip(c);
        chip.setText(label);
        chip.setTextSize(12);
        chip.setClickable(false);
        chip.setCheckable(false);
        chip.setEnsureMinTouchTargetSize(false);
        chip.setChipMinHeight(dp(c, 26));
        chip.setTextStartPadding(dp(c, 2));
        chip.setTextEndPadding(dp(c, 2));
        chip.setChipBackgroundColor(ColorStateList.valueOf(Color.WHITE));
        chip.setTextColor(ContextCompat.getColor(c, R.color.text_main));
        chip.setChipStrokeColor(ColorStateList.valueOf(
                ContextCompat.getColor(c, match ? R.color.chip_match : R.color.chip_mismatch)));
        chip.setChipStrokeWidth(dp(c, 1.5f));
        group.addView(chip);
    }
}
