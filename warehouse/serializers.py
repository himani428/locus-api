import re

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import Activity, Location, Pallet, Role, Shuttle, User

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
CODE_RE = re.compile(r"^[A-Ea-e][1-5]$")


class PalletSerializer(serializers.ModelSerializer):
    location = serializers.CharField(source="location.code")
    loaded_by = serializers.CharField(source="loaded_by.username", default=None)

    class Meta:
        model = Pallet
        fields = ["id", "number", "barcode", "product_name", "quantity", "location", "loaded_by", "loaded_at"]


class ActivitySerializer(serializers.ModelSerializer):
    class Meta:
        model = Activity
        fields = ["id", "kind", "pallet_number", "barcode", "product_name", "quantity", "location_code", "actor", "created_at"]


class ShuttleSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = Shuttle
        fields = ["identifier", "status", "status_label", "battery_percent", "updated_at"]


class LoadSerializer(serializers.Serializer):
    """Input validation for Load. Normalises ids to upper case so 'p-1' and 'P-1' can't coexist."""

    pallet_number = serializers.CharField(max_length=32)
    barcode = serializers.CharField(max_length=64)
    product_name = serializers.CharField(max_length=120)
    quantity = serializers.IntegerField(min_value=1, max_value=100000)
    destination = serializers.CharField(max_length=2)

    def _identifier(self, value, label):
        value = value.strip().upper()
        if not ID_RE.match(value):
            raise serializers.ValidationError(f"{label} may only contain letters, numbers, dots, dashes and underscores.")
        return value

    def validate_pallet_number(self, v):
        return self._identifier(v, "Pallet number")

    def validate_barcode(self, v):
        return self._identifier(v, "Barcode")

    def validate_destination(self, v):
        v = v.strip().upper()
        if v == "A1":
            raise serializers.ValidationError("A1 is the transfer point. Choose a storage location.")
        if not CODE_RE.match(v):
            raise serializers.ValidationError("Destination must be a location from B1 to E5 (columns A–E, rows 1–5).")
        return v


class UnloadSerializer(serializers.Serializer):
    pallet_id = serializers.IntegerField(required=False)


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "role", "is_active", "date_joined", "last_login"]


def _check_password(password, user=None):
    if re.search(r"\s", password):
        raise serializers.ValidationError("Password must not contain spaces.")
    try:
        validate_password(password, user=user)
    except DjangoValidationError as e:
        raise serializers.ValidationError(list(e.messages))
    return password


class UserCreateSerializer(serializers.Serializer):
    username = serializers.RegexField(r"^[A-Za-z0-9._-]{3,30}$", error_messages={
        "invalid": "Username must be 3–30 characters: letters, numbers, dots, dashes, underscores."})
    password = serializers.CharField(max_length=128, write_only=True, trim_whitespace=False)
    role = serializers.ChoiceField(choices=[Role.AUDITOR, Role.TECHNICIAN])

    def validate_username(self, v):
        if User.objects.filter(username__iexact=v).exists():
            raise serializers.ValidationError("That username is taken.")
        return v

    def validate_password(self, v):
        return _check_password(v)

    def create(self, data):
        return User.objects.create_user(username=data["username"], password=data["password"], role=data["role"])


class UserUpdateSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=[Role.AUDITOR, Role.TECHNICIAN], required=False)
    is_active = serializers.BooleanField(required=False)


class PasswordResetSerializer(serializers.Serializer):
    password = serializers.CharField(max_length=128, trim_whitespace=False)

    def validate_password(self, v):
        return _check_password(v, user=self.context.get("target"))
