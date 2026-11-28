from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class Role(models.TextChoices):
    ADMIN = "admin", "Admin"
    AUDITOR = "auditor", "Auditor"
    TECHNICIAN = "technician", "Technician"


class User(AbstractUser):
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.TECHNICIAN)


class AuthToken(models.Model):
    """Opaque bearer token. Only a SHA-256 hash is stored; one row per login/device."""

    key_hash = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="auth_tokens")
    created = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()


class Location(models.Model):
    """One cell of the 5x5 floor. A1 is the transfer point; the other 24 are storage."""

    code = models.CharField(max_length=2, unique=True)
    column = models.CharField(max_length=1)
    row = models.PositiveSmallIntegerField()
    is_transfer_point = models.BooleanField(default=False)

    class Meta:
        ordering = ["row", "column"]  # row-major, matches how the grid is drawn

    def __str__(self):
        return self.code


class Pallet(models.Model):
    """A pallet currently in the warehouse. Unloading deletes the row (history lives in Activity).

    Occupancy rules are enforced by the database, not just by application code:
    location is OneToOne (a storage location holds one pallet), number and barcode are unique.
    """

    number = models.CharField(max_length=32, unique=True)
    barcode = models.CharField(max_length=64, unique=True)
    product_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    location = models.OneToOneField(Location, on_delete=models.PROTECT, related_name="pallet")
    loaded_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    loaded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(quantity__gte=1), name="pallet_quantity_gte_1")]


class Activity(models.Model):
    """Append-only audit trail. Pallet data is copied in because the pallet row is deleted on unload."""

    class Kind(models.TextChoices):
        LOAD = "load", "Load"
        UNLOAD = "unload", "Unload"

    kind = models.CharField(max_length=8, choices=Kind.choices)
    pallet_number = models.CharField(max_length=32)
    barcode = models.CharField(max_length=64)
    product_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField()
    location_code = models.CharField(max_length=2)
    actor = models.CharField(max_length=150)
    user = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class OccupancySnapshot(models.Model):
    """End-of-day count of occupied storage locations for one calendar day (see DESIGN.md)."""

    date = models.DateField(unique=True)
    occupied = models.PositiveSmallIntegerField()


class Shuttle(models.Model):
    class Status(models.TextChoices):
        IDLE = "idle", "Idle"
        MOVING = "moving", "Moving"
        CHARGING = "charging", "Charging"
        MAINTENANCE = "maintenance", "Maintenance"

    identifier = models.CharField(max_length=32, unique=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.IDLE)
    battery_percent = models.PositiveSmallIntegerField(validators=[MaxValueValidator(100)])
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(battery_percent__lte=100), name="shuttle_battery_lte_100")]
