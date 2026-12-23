import django_filters
from django.db.models import F, Q

from .models import Product


class ProductFilter(django_filters.FilterSet):
    category = django_filters.NumberFilter(method="filter_category")
    stock_status = django_filters.ChoiceFilter(
        choices=[("in", "In Stock"), ("low", "Low Stock"), ("out", "Out of Stock")],
        method="filter_stock_status",
    )

    class Meta:
        model = Product
        fields = ["category", "stock_status", "brand_name", "is_active"]

    def filter_category(self, queryset, name, value):
        # Match either the category directly or any of its subcategories
        return queryset.filter(Q(category_id=value) | Q(category__parent_id=value))

    def filter_stock_status(self, queryset, name, value):
        if value == "out":
            return queryset.filter(stock_qty__lte=0)
        if value == "low":
            return queryset.filter(stock_qty__gt=0, stock_qty__lte=F("low_stock_threshold"))
        if value == "in":
            return queryset.filter(stock_qty__gt=F("low_stock_threshold"))
        return queryset
