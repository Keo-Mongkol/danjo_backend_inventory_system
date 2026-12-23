from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("staff_code", "username", "full_name", "email", "role", "is_active")
    list_filter = ("role", "is_active")
    search_fields = ("staff_code", "username", "full_name", "email")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Staff Info", {"fields": ("staff_code", "full_name", "phone", "role")}),
    )
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ("Staff Info", {"fields": ("full_name", "email", "phone", "role")}),
    )
