import time

from django.core.management.base import BaseCommand

from core import services


class Command(BaseCommand):
    help = "Index LeakTrace contract events into PostgreSQL (idempotent, safe to restart)."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Sync to the chain head and exit.")
        parser.add_argument("--interval", type=float, default=2.0, help="Seconds between polls.")

    def handle(self, *args, once=False, interval=2.0, **options):
        while True:
            try:
                n = services.sync_once()
                if n:
                    self.stdout.write(f"indexed {n} new event(s)")
            except Exception as exc:  # keep the worker alive on RPC hiccups
                self.stderr.write(f"sync failed: {exc}")
            if once:
                return
            time.sleep(interval)
