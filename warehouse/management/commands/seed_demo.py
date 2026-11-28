"""Idempotent demo setup: locations, shuttle, demo accounts, sample pallets and 7-day history.

Safe to run repeatedly: existing rows are left alone, demo accounts are created or updated in place,
and sample pallets/history are only inserted into an *empty* warehouse / for missing days.
Credentials come from EVAL_* environment variables (never hard-coded).
"""
import os
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from warehouse.models import Activity, Location, OccupancySnapshot, Pallet, Role, Shuttle, User

ACCOUNTS = [("ADMIN", "demo_admin", Role.ADMIN), ("AUDITOR", "demo_auditor", Role.AUDITOR),
            ("TECHNICIAN", "demo_technician", Role.TECHNICIAN)]

# (pallet no., barcode, product, quantity, location) - synthetic.
SAMPLE_PALLETS = [
    ("PAL-1001", "8901234500011", "Corrugated boxes (medium)", 400, "B1"),
    ("PAL-1002", "8901234500028", "Bubble wrap rolls", 120, "C1"),
    ("PAL-1003", "8901234500035", "Thermal label rolls", 960, "E1"),
    ("PAL-1004", "8901234500042", "Stretch film 20in", 144, "B2"),
    ("PAL-1005", "8901234500059", "Pallet strapping, 12mm", 60, "D2"),
    ("PAL-1006", "8901234500066", "Corrugated boxes (large)", 250, "A3"),
    ("PAL-1007", "8901234500073", "Packing tape, clear", 720, "C3"),
    ("PAL-1008", "8901234500080", "Bubble wrap rolls", 90, "E3"),
    ("PAL-1009", "8901234500097", "Void-fill paper", 300, "B4"),
    ("PAL-1010", "8901234500103", "Thermal label rolls", 480, "D4"),
    ("PAL-1011", "8901234500110", "Stretch film 20in", 96, "A5"),
    ("PAL-1012", "8901234500127", "Corrugated boxes (medium)", 350, "C5"),
]
# days-ago -> occupied storage locations at end of that day (synthetic, deterministic).
SAMPLE_HISTORY = {6: 6, 5: 8, 4: 7, 3: 10, 2: 11, 1: 13}


class Command(BaseCommand):
    help = "Create locations, shuttle, demo accounts and sample data (idempotent)."

    @transaction.atomic
    def handle(self, *args, **opts):
        self.seed_locations()
        self.seed_shuttle()
        technician = self.seed_users()
        self.seed_stock_and_history(technician)
        self.stdout.write(self.style.SUCCESS("Demo data ready."))

    def seed_locations(self):
        for row in range(1, 6):
            for col in "ABCDE":
                Location.objects.get_or_create(
                    code=f"{col}{row}", defaults={"column": col, "row": row, "is_transfer_point": (col, row) == ("A", 1)})

    def seed_shuttle(self):
        Shuttle.objects.get_or_create(identifier="SHT-01", defaults={"status": Shuttle.Status.IDLE, "battery_percent": 87})

    def seed_users(self):
        technician = None
        for key, default_name, role in ACCOUNTS:
            username = os.environ.get(f"EVAL_{key}_USERNAME") or default_name
            password = os.environ.get(f"EVAL_{key}_PASSWORD")
            if not password:
                self.stderr.write(f"EVAL_{key}_PASSWORD is not set - skipping account '{username}'.")
                continue
            user, created = User.objects.get_or_create(username=username, defaults={"role": role})
            user.role, user.is_active = role, True
            if created or not user.check_password(password):
                user.set_password(password)
            user.save()
            self.stdout.write(f"{'Created' if created else 'Updated'} {role} account '{username}'.")
            if role == Role.TECHNICIAN:
                technician = user
        return technician

    def seed_stock_and_history(self, technician):
        today = timezone.localdate()
        for days_ago, occupied in SAMPLE_HISTORY.items():
            OccupancySnapshot.objects.get_or_create(date=today - timedelta(days=days_ago), defaults={"occupied": occupied})

        if Pallet.objects.exists() or Activity.objects.exists():
            self.stdout.write("Warehouse already has data - sample pallets not added.")
            return
        now = timezone.now()
        for i, (number, barcode, product, qty, code) in enumerate(SAMPLE_PALLETS):
            loaded_at = now - timedelta(minutes=45 * (len(SAMPLE_PALLETS) - i))
            pallet = Pallet.objects.create(
                number=number, barcode=barcode, product_name=product, quantity=qty,
                location=Location.objects.get(code=code), loaded_by=technician, loaded_at=loaded_at)
            Activity.objects.create(
                kind=Activity.Kind.LOAD, pallet_number=number, barcode=barcode, product_name=product,
                quantity=qty, location_code=code, actor=technician.username if technician else "seed",
                user=technician, created_at=loaded_at)
        self.stdout.write(f"Added {len(SAMPLE_PALLETS)} sample pallets.")
