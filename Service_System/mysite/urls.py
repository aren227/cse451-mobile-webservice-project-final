from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.conf.urls.static import static
from django.views.static import serve
from rest_framework.authtoken.views import obtain_auth_token

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('blog.urls')),
    path('', include('search.urls')),
    path('api/', include('search.api_urls')),
    path('accounts/', include('django.contrib.auth.urls')),
    path('api-token-auth/', obtain_auth_token),
]

urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
# 개발 서버의 media는 지도·중간 과제 이미지만. CCTV 이미지(media/sightings/)는 공개 URL로 서빙하지 않고
# 인증된 /api/sightings/{id}/image/, /frame/ 로만 제공
if settings.DEBUG:
    urlpatterns += [re_path(r'^media/(?P<path>(?:maps|blog_image)/.*)$', serve,
                            {'document_root': settings.MEDIA_ROOT})]
