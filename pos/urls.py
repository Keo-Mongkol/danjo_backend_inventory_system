from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import OrderViewSet, ReturnViewSet

router = DefaultRouter()
router.register("orders", OrderViewSet, basename="order")
router.register("returns", ReturnViewSet, basename="return")

urlpatterns = [
    path("", include(router.urls)),
]
