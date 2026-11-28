"""DESTRUCTIVE (opt-in): wipe pallets, activity and history, then re-seed. Users are kept."""
import os

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from warehouse.models import Activity, OccupancySnapshot, Pallet


class Command(BaseCommand):
    help = "Reset warehouse data in the SQLite file named by SQLITE_PATH. Requires --yes."

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="Confirm the reset.")

    def handle(self, *args, **opts):
        if os.environ.get("DATABASE_URL"):
            raise CommandError("Refusing to reset a DATABASE_URL (hosted) database.")
        if not os.environ.get("SQLITE_PATH"):
            raise CommandError("Set SQLITE_PATH explicitly so it is clear which database is reset.")
        if not opts["yes"]:
            raise CommandError(f"This deletes all pallets/activity/history in {connection.settings_dict['NAME']}. Re-run with --yes.")
        with transaction.atomic():
            Pallet.objects.all().delete()
            Activity.objects.all().delete()
            OccupancySnapshot.objects.all().delete()
        call_command("seed_demo")
