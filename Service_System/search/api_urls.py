from django.urls import path

from . import views

# /api/ 아래 (contracts §5.3)
urlpatterns = [
    path('me/', views.MeView.as_view()),
    path('vocab/', views.VocabView.as_view()),
    path('cameras/', views.CameraListView.as_view()),
    path('cameras/bulk/', views.CameraBulkView.as_view()),
    path('places/', views.PlaceListView.as_view()),
    path('places/bulk/', views.PlaceBulkView.as_view()),
    path('map/', views.MapView.as_view()),
    path('sightings/', views.SightingListView.as_view()),
    path('sightings/<int:pk>/', views.SightingDetailView.as_view()),
    path('sightings/<int:pk>/image/', views.SightingImageView.as_view(field='image'), name='sighting-image'),
    path('sightings/<int:pk>/frame/', views.SightingImageView.as_view(field='frame_image'), name='sighting-frame'),
    path('cases/', views.CaseListView.as_view()),
    path('cases/<int:pk>/', views.CaseDetailView.as_view()),
    path('cases/<int:pk>/rerank/', views.CaseRerankView.as_view()),
    path('cases/<int:pk>/close/', views.CaseCloseView.as_view()),
    path('search-jobs/', views.SearchJobListView.as_view()),
    path('search-jobs/<int:pk>/embedding/', views.SearchJobEmbeddingView.as_view()),
    path('candidates/<int:pk>/route/', views.CandidateRouteView.as_view()),
    path('candidates/<int:pk>/confirm/', views.CandidateConfirmView.as_view()),
    path('alerts/', views.AlertListView.as_view()),
    path('alerts/<int:pk>/seen/', views.AlertSeenView.as_view()),
]
