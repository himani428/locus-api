import threading
from datetime import timedelta

from django.core.management import call_command
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Activity, OccupancySnapshot, Pallet, Role, User

LOAD = {"pallet_number": "t-1", "barcode": "bc-1", "product_name": "Widgets", "quantity": 5, "destination": "b2"}


class ApiTests(TransactionTestCase):
    def setUp(self):
        call_command("seed_demo", verbosity=0)
        Pallet.objects.all().delete(); Activity.objects.all().delete()
        self.users = {r: User.objects.create_user(f"u_{r}", password="Sup3r-secret-pw", role=r) for r in Role.values}

    def client_as(self, role):
        c = APIClient()
        r = c.post("/api/auth/login/", {"username": f"u_{role}", "password": "Sup3r-secret-pw"}, format="json")
        self.assertEqual(r.status_code, 200)
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['token']}")
        return c

    # --- permissions
    def test_unauthenticated_is_401(self):
        self.assertEqual(APIClient().get("/api/warehouse/").status_code, 401)

    def test_role_matrix(self):
        tech, aud, adm = (self.client_as(r) for r in ("technician", "auditor", "admin"))
        self.assertEqual(aud.post("/api/pallets/load/", LOAD, format="json").status_code, 403)
        self.assertEqual(tech.get("/api/dashboard/").status_code, 403)
        self.assertEqual(tech.get("/api/users/").status_code, 403)
        self.assertEqual(aud.get("/api/users/").status_code, 403)
        for c in (tech, aud, adm):
            self.assertEqual(c.get("/api/warehouse/").status_code, 200)
            self.assertEqual(c.get("/api/shuttle/").status_code, 200)
        self.assertEqual(adm.get("/api/dashboard/").status_code, 200)
        self.assertEqual(aud.get("/api/dashboard/").status_code, 200)
        self.assertEqual(adm.post("/api/pallets/load/", {**LOAD, "destination": "C3", "pallet_number": "a", "barcode": "a"}, format="json").status_code, 201)

    # --- load / unload rules
    def test_load_then_unload(self):
        tech = self.client_as("technician")
        r = tech.post("/api/pallets/load/", LOAD, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual((r.data["number"], r.data["barcode"], r.data["location"]), ("T-1", "BC-1", "B2"))
        w = tech.get("/api/warehouse/").data
        self.assertEqual((w["stats"]["occupied"], w["stats"]["free"]), (1, 23))
        r = tech.post("/api/locations/B2/unload/", {"pallet_id": r.data["id"]}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Pallet.objects.count(), 0)
        self.assertEqual(Activity.objects.count(), 2)

    def test_load_conflicts(self):
        tech = self.client_as("technician")
        tech.post("/api/pallets/load/", LOAD, format="json")
        r = tech.post("/api/pallets/load/", {**LOAD, "pallet_number": "x", "barcode": "y"}, format="json")
        self.assertEqual((r.status_code, r.data["code"]), (409, "location_occupied"))
        r = tech.post("/api/pallets/load/", {**LOAD, "destination": "C3", "barcode": "y"}, format="json")
        self.assertEqual((r.status_code, r.data["code"]), (409, "duplicate_pallet_number"))
        r = tech.post("/api/pallets/load/", {**LOAD, "destination": "C3", "pallet_number": "x"}, format="json")
        self.assertEqual((r.status_code, r.data["code"]), (409, "duplicate_barcode"))
        self.assertEqual(Pallet.objects.count(), 1)

    def test_load_validation(self):
        tech = self.client_as("technician")
        for bad in ({"destination": "A1"}, {"destination": "F9"}, {"quantity": 0}, {"quantity": "abc"},
                    {"pallet_number": ""}, {"barcode": "has space"}, {"product_name": "   "}):
            r = tech.post("/api/pallets/load/", {**LOAD, **bad}, format="json")
            self.assertEqual(r.status_code, 400, bad)
            self.assertIn("errors", r.data)
        self.assertEqual(Pallet.objects.count(), 0)

    def test_unload_empty_and_stale(self):
        tech = self.client_as("technician")
        self.assertEqual(tech.post("/api/locations/D4/unload/", {}, format="json").data["code"], "location_empty")
        pid = tech.post("/api/pallets/load/", LOAD, format="json").data["id"]
        r = tech.post("/api/locations/B2/unload/", {"pallet_id": pid + 99}, format="json")
        self.assertEqual((r.status_code, r.data["code"]), (409, "pallet_changed"))
        self.assertEqual(tech.post("/api/locations/A1/unload/", {}, format="json").status_code, 403)

    def test_database_constraint_blocks_double_booking(self):
        """Even bypassing the service layer, the DB refuses two pallets in one location."""
        from django.db import IntegrityError, transaction
        from .models import Location
        loc = Location.objects.get(code="E5")
        Pallet.objects.create(number="A", barcode="A", product_name="p", quantity=1, location=loc)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Pallet.objects.create(number="B", barcode="B", product_name="p", quantity=1, location=loc)

    # --- user admin
    def test_admin_user_lifecycle(self):
        adm = self.client_as("admin")
        r = adm.post("/api/users/", {"username": "newbie", "password": "Another-Pass-77", "role": "technician"}, format="json")
        self.assertEqual(r.status_code, 201)
        uid = r.data["id"]
        self.assertEqual(adm.post("/api/users/", {"username": "NEWBIE", "password": "Another-Pass-77", "role": "auditor"}, format="json").status_code, 400)
        self.assertEqual(adm.post("/api/users/", {"username": "x1x1x", "password": "short", "role": "auditor"}, format="json").status_code, 400)
        self.assertEqual(adm.post("/api/users/", {"username": "boss1", "password": "Another-Pass-77", "role": "admin"}, format="json").status_code, 400)
        c = APIClient()
        self.assertEqual(c.post("/api/auth/login/", {"username": "newbie", "password": "Another-Pass-77"}, format="json").status_code, 200)
        self.assertEqual(adm.post(f"/api/users/{uid}/reset-password/", {"password": "Fresh-Pass-4242"}, format="json").status_code, 200)
        self.assertEqual(c.post("/api/auth/login/", {"username": "newbie", "password": "Another-Pass-77"}, format="json").status_code, 401)
        ok = c.post("/api/auth/login/", {"username": "newbie", "password": "Fresh-Pass-4242"}, format="json")
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {ok.data['token']}")
        self.assertEqual(adm.delete(f"/api/users/{uid}/").status_code, 200)
        self.assertEqual(c.get("/api/warehouse/").status_code, 401)  # live session killed
        self.assertEqual(APIClient().post("/api/auth/login/", {"username": "newbie", "password": "Fresh-Pass-4242"}, format="json").status_code, 401)

    def test_admin_cannot_modify_admins(self):
        adm = self.client_as("admin")
        aid = self.users["admin"].id
        self.assertEqual(adm.delete(f"/api/users/{aid}/").status_code, 403)
        self.assertEqual(adm.patch(f"/api/users/{aid}/", {"role": "auditor"}, format="json").status_code, 403)

    def test_expired_token_rejected(self):
        c = self.client_as("technician")
        from .models import AuthToken
        AuthToken.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(c.get("/api/warehouse/").status_code, 401)

    # --- history
    def test_history_has_seven_days_and_today_is_live(self):
        today = timezone.localdate()
        OccupancySnapshot.objects.all().delete()
        for i, n in ((1, 4), (3, 9)):
            OccupancySnapshot.objects.update_or_create(date=today - timedelta(days=i), defaults={"occupied": n})
        tech, aud = self.client_as("technician"), self.client_as("auditor")
        tech.post("/api/pallets/load/", LOAD, format="json")
        h = aud.get("/api/dashboard/").data["history"]
        self.assertEqual(len(h), 7)
        self.assertEqual(h[-1]["source"], "live"); self.assertEqual(h[-1]["occupied"], 1)
        self.assertEqual(h[-2]["occupied"], 4); self.assertEqual(h[-4]["occupied"], 9)
        self.assertEqual(h[-3]["source"], "derived"); self.assertEqual(h[-3]["occupied"], 9)  # carried forward
        self.assertTrue(all(r["occupied"] + r["free"] == 24 for r in h))

    def test_seed_is_idempotent(self):
        call_command("seed_demo", verbosity=0); call_command("seed_demo", verbosity=0)
        self.assertEqual(User.objects.filter(role="admin").count(), 1 if not User.objects.filter(username="demo_admin").exists() else 2)
        from .models import Location
        self.assertEqual(Location.objects.count(), 25)


class ConcurrencyTests(TransactionTestCase):
    """Two simultaneous loads to the same location: exactly one may win."""

    def test_simultaneous_loads_same_location(self):
        call_command("seed_demo", verbosity=0)
        Pallet.objects.all().delete()
        u = User.objects.create_user("tech_c", password="Sup3r-secret-pw", role=Role.TECHNICIAN)
        results = []

        def go(i):
            c = APIClient(); c.force_authenticate(u)
            try:
                results.append(c.post("/api/pallets/load/", {**LOAD, "pallet_number": f"p{i}", "barcode": f"b{i}"}, format="json").status_code)
            finally:
                connection.close()

        threads = [threading.Thread(target=go, args=(i,)) for i in range(4)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(sorted(results), [201, 409, 409, 409])
        self.assertEqual(Pallet.objects.count(), 1)
