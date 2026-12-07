package com.example.photoviewer;

import android.graphics.Typeface;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.TextView;

import androidx.annotation.NonNull;
import androidx.recyclerview.widget.RecyclerView;

import java.util.List;

/** 사진 + 세 줄 글자 목록 (목격 기록 목록, 알림 목록 공용). T = 행에 붙여 둘 모델 (Sighting 또는 Alert) */
public class SightingAdapter<T> extends RecyclerView.Adapter<SightingAdapter.Holder> {

    /** 한 행: 사진 주소, 제목, 설명, 부가 정보, 굵게(안 본 알림), 눌렀을 때 쓸 모델 */
    static class Row<T> {
        final String imageUrl, title, sub, meta;
        final boolean bold;
        final T data;

        Row(String imageUrl, String title, String sub, String meta, boolean bold, T data) {
            this.imageUrl = imageUrl;
            this.title = title;
            this.sub = sub;
            this.meta = meta;
            this.bold = bold;
            this.data = data;
        }
    }

    interface OnRowClick<T> {
        void onClick(Row<T> row);
    }

    private final List<Row<T>> rows;
    private final OnRowClick<T> listener;

    SightingAdapter(List<Row<T>> rows, OnRowClick<T> listener) {
        this.rows = rows;
        this.listener = listener;
    }

    @NonNull
    @Override
    public Holder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        return new Holder(LayoutInflater.from(parent.getContext()).inflate(R.layout.item_sighting, parent, false));
    }

    @Override
    public void onBindViewHolder(@NonNull Holder h, int position) {
        Row<T> r = rows.get(position);
        ApiClient.loadImage(h.thumb, r.imageUrl, 192);
        h.title.setText(r.title);
        h.title.setTypeface(null, r.bold ? Typeface.BOLD : Typeface.NORMAL);
        h.sub.setText(r.sub);
        h.meta.setText(r.meta);
        h.itemView.setOnClickListener(v -> listener.onClick(r));
    }

    @Override
    public int getItemCount() {
        return rows.size();
    }

    static class Holder extends RecyclerView.ViewHolder {
        final ImageView thumb;
        final TextView title, sub, meta;

        Holder(View v) {
            super(v);
            thumb = v.findViewById(R.id.image_thumb);
            title = v.findViewById(R.id.text_title);
            sub = v.findViewById(R.id.text_sub);
            meta = v.findViewById(R.id.text_meta);
        }
    }
}
