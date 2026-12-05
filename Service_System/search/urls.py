from django.urls import path

from . import web_views

# 목격 기록 Image blog (웹 화면)
urlpatterns = [
    path('sightings/', web_views.sighting_list, name='sighting_list'),
    path('sightings/<int:pk>/', web_views.sighting_detail, name='sighting_detail'),
]
