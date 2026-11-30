from time import sleep

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from adc.knowledge.embeddings import embedding_model
from adc.knowledge.ingestion import process_next


class Command(BaseCommand):
    help = "Process uploaded knowledge documents from the runtime PostgreSQL queue."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Process at most one pending document.")
        parser.add_argument("--prepare-model", action="store_true", help="Prepare the local embedding model before processing.")

    def handle(self, *args, once, prepare_model, **options):
        if prepare_model:
            embedding_model()
            self.stdout.write("Local Chinese embedding model is ready.")
        if once:
            process_next()
            return
        while True:
            close_old_connections()
            if not process_next():
                sleep(2)
