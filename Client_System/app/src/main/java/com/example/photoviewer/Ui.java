package com.example.photoviewer;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Paint;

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

    static int scoreColor(Context c, double v) {
        if (v >= 0.8) {
            return ContextCompat.getColor(c, R.color.chip_match);
        }
        if (v >= 0.6) {
            return Color.parseColor("#E08E00");
        }
        return ContextCompat.getColor(c, R.color.text_sub);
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
     * matched_attrs → 칩. 검색한 값을 이름으로 쓰고, 부분 일치·불일치면 목격 값도 붙임.
     * 일치 = 초록, 부분 일치 = 노랑, 불일치 = 회색(취소선), 알 수 없음 = 테두리만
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
            String label = Vocab.chipLabel(f, query == null ? null : query.get(f));
            String seenValue = seen == null ? null : seen.get(f);
            if (("partial".equals(state) || "mismatch".equals(state)) && seenValue != null) {
                label += " → " + Vocab.shortKo(f, seenValue);
            } else if ("unknown".equals(state)) {
                label += " ?";
            }
            addChip(group, label, state);
        }
    }

    static void addChip(ChipGroup group, String label, String state) {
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
        int bg;
        int fg;
        int stroke = Color.TRANSPARENT;
        switch (state) {
            case "match":
                bg = ContextCompat.getColor(c, R.color.chip_match);
                fg = Color.WHITE;
                break;
            case "partial":
                bg = ContextCompat.getColor(c, R.color.chip_partial);
                fg = Color.parseColor("#3E2700");
                break;
            case "mismatch":
                bg = ContextCompat.getColor(c, R.color.chip_mismatch);
                fg = Color.parseColor("#4A4F55");
                chip.setPaintFlags(chip.getPaintFlags() | Paint.STRIKE_THRU_TEXT_FLAG);
                break;
            default:  // unknown: 목격 사진에서 판단 불가
                bg = Color.WHITE;
                fg = ContextCompat.getColor(c, R.color.chip_unknown);
                stroke = fg;
                break;
        }
        chip.setChipBackgroundColor(ColorStateList.valueOf(bg));
        chip.setTextColor(fg);
        chip.setChipStrokeColor(ColorStateList.valueOf(stroke));
        chip.setChipStrokeWidth(stroke == Color.TRANSPARENT ? 0 : dp(c, 1));
        group.addView(chip);
    }
}
