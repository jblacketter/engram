from django.core.management.base import BaseCommand

from core.models import Memory
from core.services import secret_scan
from core.services.memory_service import CHECKED_FIELDS


class Command(BaseCommand):
    help = (
        "List stored memories that contain something that looks like a secret. "
        "Read-only, and never prints the value. Exits 1 if it finds any."
    )

    def handle(self, *args, **options):
        scanned = flagged = 0
        for memory in Memory.objects.only("id", *CHECKED_FIELDS).iterator(chunk_size=200):
            scanned += 1
            places = secret_scan.collect({name: getattr(memory, name) for name in CHECKED_FIELDS})
            flagged += bool(places)
            for where, rule in places:
                self.stdout.write(f"{memory.id}  {where}: looks like {rule}")
        self.stdout.write(f"{scanned} memories scanned, {flagged} with possible secrets")
        if flagged:
            raise SystemExit(1)
