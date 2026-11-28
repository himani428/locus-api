"""Warehouse business rules. Views stay thin; every state change goes through here."""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from .errors import WarehouseConflict
from .models import Activity, Location, OccupancySnapshot, Pallet


def storage_total():
    return Location.objects.filter(is_transfer_point=False).count()


def _diagnose_load_conflict(number, barcode, location):
    """Turn 'something violated a constraint' into a specific, user-readable conflict."""
    if Pallet.objects.filter(location=location).exists():
        return WarehouseConflict(
            f"Location {location.code} is already occupied. Choose a free location.",
            "location_occupied", "destination",
        )
    if Pallet.objects.filter(number=number).exists():
        return WarehouseConflict(f"Pallet number {number} is already in the warehouse.", "duplicate_pallet_number", "pallet_number")
    if Pallet.objects.filter(barcode=barcode).exists():
        return WarehouseConflict(f"Barcode {barcode} is already assigned to a pallet in the warehouse.", "duplicate_barcode", "barcode")
    return WarehouseConflict("The warehouse state changed while loading. Please try again.", "conflict")


def load_pallet(*, user, number, barcode, product_name, quantity, location):
    """Palletise at A1 and shuttle to `location`, as one atomic step.

    No check-then-write: we just try the insert and let the DB constraints decide, so two
    simultaneous requests for the same location/number/barcode cannot both win.
    """
    try:
        with transaction.atomic():
            pallet = Pallet.objects.create(
                number=number, barcode=barcode, product_name=product_name,
                quantity=quantity, location=location, loaded_by=user,
            )
            _log(Activity.Kind.LOAD, pallet, user)
    except IntegrityError:
        raise _diagnose_load_conflict(number, barcode, location)
    return pallet


def unload_pallet(*, user, location, expected_pallet_id=None):
    """Return the pallet at `location` to A1; it leaves stock. Fails if the location is empty."""
    with transaction.atomic():
        pallet = Pallet.objects.select_for_update().filter(location=location).first()
        if pallet is None:
            raise WarehouseConflict(f"Location {location.code} is already empty.", "location_empty")
        if expected_pallet_id is not None and pallet.id != expected_pallet_id:
            raise WarehouseConflict(
                f"The pallet at {location.code} has changed since you opened it. Review it and try again.",
                "pallet_changed",
            )
        _log(Activity.Kind.UNLOAD, pallet, user)
        snapshot = {"id": pallet.id, "number": pallet.number, "barcode": pallet.barcode,
                    "product_name": pallet.product_name, "quantity": pallet.quantity, "location": location.code}
        pallet.delete()
    return snapshot


def _log(kind, pallet, user):
    Activity.objects.create(
        kind=kind, pallet_number=pallet.number, barcode=pallet.barcode,
        product_name=pallet.product_name, quantity=pallet.quantity,
        location_code=pallet.location.code, actor=user.username, user=user,
    )


def occupancy_history(days=7):
    """Occupied/free storage counts for the last `days` calendar days, oldest first.

    - Past day with a stored snapshot  -> the snapshot (source "snapshot").
    - Past day without one             -> previous day's value + that day's loads - unloads,
                                          replayed from the activity log (source "derived").
    - Today                            -> live count (source "live").
    """
    total = storage_total()
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    snaps = {s.date: s.occupied for s in OccupancySnapshot.objects.filter(date__gte=start, date__lt=today)}
    prior = OccupancySnapshot.objects.filter(date__lt=start).order_by("-date").first()
    prev = prior.occupied if prior else 0

    net = {}
    for a in Activity.objects.filter(created_at__gte=timezone.now() - timedelta(days=days + 1)):
        d = timezone.localtime(a.created_at).date()
        net[d] = net.get(d, 0) + (1 if a.kind == Activity.Kind.LOAD else -1)

    rows = []
    for i in range(days):
        day = start + timedelta(days=i)
        if day == today:
            occupied, source = Pallet.objects.count(), "live"
        elif day in snaps:
            occupied, source = snaps[day], "snapshot"
        else:
            occupied, source = max(0, min(total, prev + net.get(day, 0))), "derived"
        prev = occupied
        rows.append({"date": day.isoformat(), "occupied": occupied, "free": total - occupied, "source": source})
    return rows
