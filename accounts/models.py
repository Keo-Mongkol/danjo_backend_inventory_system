from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        MANAGER = "MANAGER", "Manager"
        CASHIER = "CASHIER", "Cashier"

    staff_code = models.CharField(max_length=20, unique=True, blank=True, null=True)
    full_name = models.CharField(max_length=150, blank=True)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=30, blank=True)
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.CASHIER,
    )

    REQUIRED_FIELDS = ["email", "full_name"]

    def save(self, *args, **kwargs):
        if not self.full_name:
            combined = f"{self.first_name} {self.last_name}".strip()
            self.full_name = combined or self.username
        super().save(*args, **kwargs)
        if not self.staff_code:
            self.staff_code = f"STF-{self.pk:04d}"
            super().save(update_fields=["staff_code"])

    @property
    def is_manager(self) -> bool:
        return self.role == self.Role.MANAGER or self.is_superuser

    def __str__(self) -> str:
        return f"{self.full_name} ({self.role})"
