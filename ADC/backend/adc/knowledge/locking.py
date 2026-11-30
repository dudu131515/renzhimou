from django.db import connections


def lock_document_group(group_id):
    key = int.from_bytes(group_id.bytes[:8], "big", signed=True)
    with connections["runtime"].cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [key])
