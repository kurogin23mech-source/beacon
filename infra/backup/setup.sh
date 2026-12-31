#!/usr/bin/env bash

set -euo pipefail

GCP_PROJECT="${GCP_PROJECT:-beacon-cloud-96f5f}"
REGION="${REGION:-asia-northeast1}"
BACKUP_BUCKET="${BACKUP_BUCKET:-beacon-firestore-backups}"
JOB_NAME="beacon-firestore-backup"
IMAGE="gcr.io/${GCP_PROJECT}/${JOB_NAME}"
SERVICE_ACCOUNT="192136550838-compute@developer.gserviceaccount.com"
SCHEDULER_SA="${SERVICE_ACCOUNT}"

echo "=== Beacon Firestore Backup Setup ==="
echo "Project : ${GCP_PROJECT}"
echo "Region  : ${REGION}"
echo "Bucket  : ${BACKUP_BUCKET}"
echo ""

echo "[1/7] Creating GCS bucket (if not exists)..."
gsutil mb -p "${GCP_PROJECT}" -l "${REGION}" "gs://${BACKUP_BUCKET}" 2>/dev/null \
  && echo "  Created gs://${BACKUP_BUCKET}" \
  || echo "  Bucket already exists – skipping"

echo "[2/7] Applying 30-day lifecycle policy..."
gsutil lifecycle set "$(dirname "$0")/gcs_lifecycle.json" "gs://${BACKUP_BUCKET}"

echo "[3/7] Granting Storage Object Admin to service account..."
gsutil iam ch \
  "serviceAccount:${SERVICE_ACCOUNT}:roles/storage.objectAdmin" \
  "gs://${BACKUP_BUCKET}"

echo "[4/7] Granting datastore.importExportAdmin to service account..."
gcloud projects add-iam-policy-binding "${GCP_PROJECT}" \
  --member="serviceAccount:${SERVICE_ACCOUNT}" \
  --role="roles/datastore.importExportAdmin" \
  --condition=None \
  --quiet

echo "[5/7] Building and pushing backup job image..."
gcloud builds submit "$(dirname "$0")" \
  --tag "${IMAGE}" \
  --project "${GCP_PROJECT}"

echo "[6/7] Creating/updating Cloud Run Job '${JOB_NAME}'..."
gcloud run jobs create "${JOB_NAME}" \
  --image "${IMAGE}" \
  --project "${GCP_PROJECT}" \
  --region "${REGION}" \
  --service-account "${SERVICE_ACCOUNT}" \
  --set-env-vars "GCP_PROJECT=${GCP_PROJECT},BACKUP_BUCKET=${BACKUP_BUCKET}" \
  --max-retries 2 \
  --task-timeout 1800 \
  --quiet 2>/dev/null \
  || gcloud run jobs update "${JOB_NAME}" \
       --image "${IMAGE}" \
       --project "${GCP_PROJECT}" \
       --region "${REGION}" \
       --service-account "${SERVICE_ACCOUNT}" \
       --set-env-vars "GCP_PROJECT=${GCP_PROJECT},BACKUP_BUCKET=${BACKUP_BUCKET}" \
       --max-retries 2 \
       --task-timeout 1800 \
       --quiet
echo "  Cloud Run Job ready."

echo "[7/7] Creating Cloud Scheduler job (daily 02:00 JST = 17:00 UTC)..."
JOB_URI="https://${REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${GCP_PROJECT}/jobs/${JOB_NAME}:run"

gcloud scheduler jobs create http "beacon-firestore-backup-daily" \
  --project "${GCP_PROJECT}" \
  --location "${REGION}" \
  --schedule "0 17 * * *" \
  --uri "${JOB_URI}" \
  --http-method POST \
  --oauth-service-account-email "${SCHEDULER_SA}" \
  --time-zone "UTC" \
  --quiet 2>/dev/null \
  || gcloud scheduler jobs update http "beacon-firestore-backup-daily" \
       --project "${GCP_PROJECT}" \
       --location "${REGION}" \
       --schedule "0 17 * * *" \
       --uri "${JOB_URI}" \
       --http-method POST \
       --oauth-service-account-email "${SCHEDULER_SA}" \
       --time-zone "UTC" \
       --quiet
echo "  Scheduler job created/updated."

echo ""
echo "=== Setup complete ==="
echo "Exports will appear in: gs://${BACKUP_BUCKET}/YYYY-MM-DD/"
echo "Snapshots older than 30 days are deleted automatically by GCS lifecycle."
