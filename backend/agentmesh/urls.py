from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path


def healthz(_request):
    return JsonResponse({'status': 'ok', 'service': 'agentmesh'})


urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include('network.urls')),
    path('healthz/', healthz),
]
