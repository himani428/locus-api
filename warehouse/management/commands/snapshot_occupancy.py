"""Record today's occupancy as the day's snapshot. Run just before midnight (cron/scheduler)."""
from django.core.management.base import BaseCommand
from django.utils import timezone

from warehouse.models import OccupancySnapshot, Pallet


class Command(BaseCommand):
    help = "Store the current occupied-storage count as today's end-of-day snapshot."

    def handle(self, *args, **opts):
        today, n = timezone.localdate(), Pallet.objects.count()
        OccupancySnapshot.objects.update_or_create(date=today, defaults={"occupied": n})
        self.stdout.write(f"{today}: {n} occupied")
