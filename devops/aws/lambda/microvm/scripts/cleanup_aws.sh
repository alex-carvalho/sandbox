#!/usr/bin/env bash
set -euo pipefail

REGION="${1:-us-east-1}"
BUCKET_NAME="${2:-poc-lamba-microvm-25-11-26}"
IMAGE_NAME="${3:-microvm-poc-image}"
ROLE_NAME="${4:-MicrovmBuildRole}"

if [[ -z "$BUCKET_NAME" ]]; then
  echo "Usage: $0 <region> <bucket-name> [image-name|all] [role-name]"
  echo "Example: $0 us-east-1 my-microvm-poc-bucket microvm-poc-image MicrovmBuildRole"
  echo "         $0 us-east-1 my-microvm-poc-bucket all MicrovmBuildRole"
  exit 1
fi

if ! aws lambda-microvms help >/dev/null 2>&1; then
  echo "ERROR: 'aws lambda-microvms' is not available. Upgrade AWS CLI (>= 2.39.6)."
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

echo "==> Finding MicroVM images to delete (target='$IMAGE_NAME', region='$REGION')..."
if [[ "$IMAGE_NAME" == "all" ]]; then
  IMAGE_ARNS="$(aws lambda-microvms list-microvm-images \
    --region "$REGION" \
    --query "items[].imageArn" \
    --output text)"
else
  IMAGE_ARNS="$(aws lambda-microvms list-microvm-images \
    --region "$REGION" \
    --name-filter "$IMAGE_NAME" \
    --query "items[?name=='${IMAGE_NAME}'].imageArn" \
    --output text)"
fi

if [[ -z "$IMAGE_ARNS" || "$IMAGE_ARNS" == "None" ]]; then
  echo "    No matching MicroVM images found."
else
  for IMAGE_ARN in $IMAGE_ARNS; do
    echo "==> Checking active MicroVMs for image: $IMAGE_ARN"
    VM_IDS="$(aws lambda-microvms list-microvms \
      --region "$REGION" \
      --image-identifier "$IMAGE_ARN" \
      --query "items[?state!='TERMINATED'].microvmId" \
      --output text || true)"

    if [[ -n "$VM_IDS" && "$VM_IDS" != "None" ]]; then
      for VM_ID in $VM_IDS; do
        echo "    Terminating MicroVM: $VM_ID"
        aws lambda-microvms terminate-microvm \
          --region "$REGION" \
          --microvm-identifier "$VM_ID" >/dev/null || true
      done
    fi

    echo "==> Deleting MicroVM image: $IMAGE_ARN"
    aws lambda-microvms delete-microvm-image \
      --region "$REGION" \
      --image-identifier "$IMAGE_ARN" >/dev/null
    echo "    Deleted."
  done
fi

echo "==> Checking S3 bucket: $BUCKET_NAME"
if aws s3api head-bucket --bucket "$BUCKET_NAME" --region "$REGION" 2>/dev/null; then
  echo "    Emptying S3 bucket s3://$BUCKET_NAME..."
  aws s3 rm "s3://${BUCKET_NAME}" --recursive --region "$REGION"

  VERSIONS_JSON="$(aws s3api list-object-versions \
    --bucket "$BUCKET_NAME" \
    --region "$REGION" \
    --query '{Objects: [Versions[].{Key:Key,VersionId:VersionId}, DeleteMarkers[].{Key:Key,VersionId:VersionId}][]}' \
    --output json 2>/dev/null || true)"

  if [[ -n "$VERSIONS_JSON" ]] && python3 -c "import json,sys; d=json.loads(sys.argv[1]); sys.exit(0 if d.get('Objects') else 1)" "$VERSIONS_JSON"; then
    echo "    Deleting object versions and delete markers..."
    aws s3api delete-objects \
      --bucket "$BUCKET_NAME" \
      --region "$REGION" \
      --delete "$VERSIONS_JSON" >/dev/null
  fi

  echo "    Deleting S3 bucket $BUCKET_NAME..."
  aws s3api delete-bucket --bucket "$BUCKET_NAME" --region "$REGION"
  echo "    Bucket deleted."
else
  echo "    Bucket not found; skipping."
fi

echo "==> Checking IAM Role: $ROLE_NAME"
if aws iam get-role --role-name "$ROLE_NAME" >/dev/null 2>&1; then
  echo "    Deleting inline policy MicrovmBuildPolicy..."
  aws iam delete-role-policy \
    --role-name "$ROLE_NAME" \
    --policy-name "MicrovmBuildPolicy" 2>/dev/null || true

  echo "    Deleting IAM role $ROLE_NAME..."
  aws iam delete-role --role-name "$ROLE_NAME"
  echo "    Role deleted."
else
  echo "    Role not found; skipping."
fi

if [[ -d "$ROOT_DIR/build" ]]; then
  echo "==> Removing local build/ directory..."
  rm -rf "$ROOT_DIR/build"
fi

echo ""
echo "Cleanup complete!"
