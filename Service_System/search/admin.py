from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import Camera, CandidateSighting, Candidate, MapInfo, SearchCase, Sighting


@admin.register(Camera)
class CameraAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'x', 'y', 'yaw_deg', 'fov_deg', 'active')
    list_editable = ('active',)


@admin.register(MapInfo)
class MapInfoAdmin(admin.ModelAdmin):
    list_display = ('image', 'origin_x', 'origin_y', 'px_per_m', 'width_px', 'height_px', 'updated_at')


@admin.register(Sighting)
class SightingAdmin(admin.ModelAdmin):
    list_display = ('id', 'thumb', 'camera', 't_best', 'track_id', 'description_ko', 'quality')
    list_filter = ('camera', 'edge_id')
    search_fields = ('track_id', 'description_ko')
    date_hierarchy = 't_best'
    readonly_fields = ('emb_model', 'emb_dim', 'created_at')

    @admin.display(description='크롭')
    def thumb(self, obj):
        # 공개 /media/ 대신 인증된 이미지 뷰
        return format_html('<img src="{}" style="height:48px">', reverse('sighting-image', args=[obj.pk]))


class CandidateSightingInline(admin.TabularInline):
    model = CandidateSighting
    raw_id_fields = ('sighting',)
    extra = 0


@admin.register(Candidate)
class CandidateAdmin(admin.ModelAdmin):
    list_display = ('id', 'case', 'rank', 'score', 'attr_score', 'emb_score', 'confirmed')
    list_filter = ('confirmed',)
    raw_id_fields = ('rep_sighting',)
    inlines = [CandidateSightingInline]


class CandidateInline(admin.TabularInline):
    model = Candidate
    fields = ('rank', 'score', 'attr_score', 'emb_score', 'confirmed')
    readonly_fields = fields
    extra = 0
    show_change_link = True


@admin.register(SearchCase)
class SearchCaseAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'status', 'emb_status', 'missing_time', 'created_by', 'created_at')
    list_filter = ('status', 'emb_status')
    readonly_fields = ('query_text_en', 'query_emb_model', 'created_at')
    inlines = [CandidateInline]


@admin.register(CandidateSighting)
class CandidateSightingAdmin(admin.ModelAdmin):
    """후보 ↔ 목격 연결. live = 수색을 만든 뒤 실시간으로 붙음 = 알림"""
    list_display = ('id', 'candidate', 'sighting', 'score', 'live', 'seen', 'added_at')
    list_filter = ('live', 'seen')
    raw_id_fields = ('candidate', 'sighting')
