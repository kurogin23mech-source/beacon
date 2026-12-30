from __future__ import annotations

import datetime
import os
import sys

from google.cloud import firestore_admin_v1


GCP_PROJECT = os.environ.get("GCP_PROJECT", "beacon-cloud-96f5f")
BACKUP_BUCKET = os.environ.get("BACKUP_BUCKET", "beacon-firestore-backups")


def run_export() -> None:
    client = firestore_admin_v1.FirestoreAdminClient()

    today = datetime.datetime.utcnow().strftime("%Y-%m-%d")
    output_uri_prefix = f"gs://{BACKUP_BUCKET}/{today}"

    database_name = f"projects/{GCP_PROJECT}/databases/(default)"

    print(f"Starting Firestore export: project={GCP_PROJECT} → {output_uri_prefix}")

    operation = client.export_documents(
        request={
            "name": database_name,
            "output_uri_prefix": output_uri_prefix,
        }
    )

    print("Export operation started, waiting for completion...")
    result = operation.result()

    print(f"Export complete: output_uri_prefix={result.output_uri_prefix}")


if __name__ == "__main__":
    try:
        run_export()
    except Exception as exc:
        print(f"ERROR: Firestore export failed: {exc}", file=sys.stderr)
        sys.exit(1)
