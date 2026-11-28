from django.contrib.auth import authenticate
from django.db.models import Count, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import services
from .auth import issue_token, revoke_user_tokens
from .models import Activity, Location, Pallet, Role, Shuttle, User
from .permissions import CanAudit, CanOperate, IsAdmin
from .serializers import (
    ActivitySerializer, LoadSerializer, PalletSerializer, PasswordResetSerializer,
    ShuttleSerializer, UnloadSerializer, UserCreateSerializer, UserSerializer, UserUpdateSerializer,
)


def health(request):
    """Unauthenticated readiness probe; touches the DB so it only passes when the app can serve."""
    Location.objects.exists()
    return JsonResponse({"status": "ok"})


# ---- auth -------------------------------------------------------------------------------------
class LoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def get_authenticate_header(self, request):
        return "Bearer"  # bad credentials -> 401, not 403

    def post(self, request):
        username = str(request.data.get("username", "")).strip()
        password = str(request.data.get("password", ""))
        user = authenticate(request, username=username, password=password)  # rejects inactive users
        if user is None:
            raise AuthenticationFailed("Invalid username or password.")
        key, token = issue_token(user)
        user.last_login = timezone.now()
        user.save(update_fields=["last_login"])
        return Response({"token": key, "expires_at": token.expires_at, "user": UserSerializer(user).data})


class LogoutView(APIView):
    def post(self, request):
        request.auth.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


# ---- warehouse (all roles can read) -------------------------------------------------------------
def _stats():
    total = services.storage_total()
    occupied = Pallet.objects.count()
    return {
        "total_storage": total, "occupied": occupied, "free": total - occupied,
        "utilisation_pct": round(100 * occupied / total) if total else 0,
    }


class WarehouseView(APIView):
    """Everything the map needs in one request; the UI polls this."""

    def get(self, request):
        pallets = {p.location_id: p for p in Pallet.objects.select_related("location", "loaded_by")}
        locations = [
            {
                "code": loc.code, "column": loc.column, "row": loc.row,
                "is_transfer_point": loc.is_transfer_point,
                "pallet": PalletSerializer(pallets[loc.id]).data if loc.id in pallets else None,
            }
            for loc in Location.objects.all()
        ]
        return Response({"locations": locations, "stats": _stats(), "server_time": timezone.now()})


class PalletListView(APIView):
    def get(self, request):
        qs = Pallet.objects.select_related("location", "loaded_by").order_by("location__row", "location__column")
        return Response(PalletSerializer(qs, many=True).data)


class PalletDetailView(APIView):
    def get(self, request, pk):
        pallet = get_object_or_404(Pallet.objects.select_related("location", "loaded_by"), pk=pk)
        return Response(PalletSerializer(pallet).data)


class ActivityView(APIView):
    def get(self, request):
        try:
            limit = max(1, min(50, int(request.query_params.get("limit", 10))))
        except ValueError:
            limit = 10
        return Response(ActivitySerializer(Activity.objects.all()[:limit], many=True).data)


class ShuttleView(APIView):
    def get(self, request):
        shuttle = Shuttle.objects.order_by("id").first()
        if shuttle is None:
            return Response({"detail": "No shuttle is registered.", "code": "not_found", "errors": {}}, status=404)
        return Response(ShuttleSerializer(shuttle).data)


# ---- stock operations (technician + admin) ---------------------------------------------------------
class LoadView(APIView):
    permission_classes = [CanOperate]

    def post(self, request):
        s = LoadSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        location = get_object_or_404(Location, code=d["destination"], is_transfer_point=False)
        pallet = services.load_pallet(
            user=request.user, number=d["pallet_number"], barcode=d["barcode"],
            product_name=d["product_name"].strip(), quantity=d["quantity"], location=location,
        )
        return Response(PalletSerializer(pallet).data, status=status.HTTP_201_CREATED)


class UnloadView(APIView):
    permission_classes = [CanOperate]

    def post(self, request, code):
        s = UnloadSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        location = get_object_or_404(Location, code=code.upper())
        if location.is_transfer_point:
            raise PermissionDenied("A1 is the transfer point; there is nothing to unload there.")
        snapshot = services.unload_pallet(
            user=request.user, location=location, expected_pallet_id=s.validated_data.get("pallet_id"),
        )
        return Response({"unloaded": snapshot})


# ---- auditor dashboard -----------------------------------------------------------------------------
class DashboardView(APIView):
    permission_classes = [CanAudit]

    def get(self, request):
        pallets = Pallet.objects.select_related("location", "loaded_by").order_by("location__row", "location__column")
        start_of_day = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
        todays = Activity.objects.filter(created_at__gte=start_of_day)
        products = (
            Pallet.objects.values("product_name")
            .annotate(pallets=Count("id"), units=Sum("quantity")).order_by("-units", "product_name")
        )
        return Response({
            "stats": _stats(),
            "total_units": sum(p.quantity for p in pallets),
            "history": services.occupancy_history(7),
            "products": list(products),
            "pallets": PalletSerializer(pallets, many=True).data,
            "today": {
                "loads": todays.filter(kind=Activity.Kind.LOAD).count(),
                "unloads": todays.filter(kind=Activity.Kind.UNLOAD).count(),
            },
        })


# ---- user administration (admin only) ----------------------------------------------------------------
def _manageable_user(request, pk):
    """Admins can manage auditor/technician accounts only - never themselves or another admin."""
    target = get_object_or_404(User, pk=pk)
    if target.role == Role.ADMIN:
        raise PermissionDenied("Admin accounts cannot be changed here.")
    return target


class UserListView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        return Response(UserSerializer(User.objects.order_by("username"), many=True).data)

    def post(self, request):
        s = UserCreateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return Response(UserSerializer(s.save()).data, status=status.HTTP_201_CREATED)


class UserDetailView(APIView):
    permission_classes = [IsAdmin]

    def patch(self, request, pk):
        target = _manageable_user(request, pk)
        s = UserUpdateSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        for field, value in s.validated_data.items():
            setattr(target, field, value)
        target.save()
        if "role" in s.validated_data or s.validated_data.get("is_active") is False:
            revoke_user_tokens(target)  # new role/lockout takes effect immediately
        return Response(UserSerializer(target).data)

    def delete(self, request, pk):
        """'Remove access': deactivate (keeps the audit trail intact) and kill active sessions."""
        target = _manageable_user(request, pk)
        target.is_active = False
        target.save(update_fields=["is_active"])
        revoke_user_tokens(target)
        return Response(UserSerializer(target).data)


class UserPasswordView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request, pk):
        target = _manageable_user(request, pk)
        s = PasswordResetSerializer(data=request.data, context={"target": target})
        s.is_valid(raise_exception=True)
        target.set_password(s.validated_data["password"])
        target.save(update_fields=["password"])
        revoke_user_tokens(target)
        return Response({"detail": "Password updated."})
