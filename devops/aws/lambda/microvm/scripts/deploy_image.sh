#!/usr/bin/env bash
set -euo pipefail

REGION="${1:-us-east-1}"
BUCKET_NAME="${2:-poc-lamba-microvm-25-11-26}"
IMAGE_NAME="${3:-microvm-poc-image}"
ROLE_NAME="${4:-MicrovmBuildRole}"

if [[ -z "$BUCKET_NAME" ]]; then
  echo "Usage: $0 <region> <bucket-name> [image-name] [role-name]"
  echo "Example: $0 us-east-1 my-microvm-poc-bucket microvm-poc-image MicrovmBuildRole"
  exit 1
fi

if ! aws lambda-microvms help >/dev/null 2>&1; then
  echo "ERROR: 'aws lambda-microvms' is not available. Upgrade AWS CLI (>= 2.39.6)."
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
BUILD_DIR="$ROOT_DIR/build"
ZIP_PATH="$BUILD_DIR/microvm-poc.zip"

mkdir -p "$BUILD_DIR"
rm -f "$ZIP_PATH"

echo "==> Packaging app/ into $ZIP_PATH"
(cd "$ROOT_DIR/app" && zip -r "$ZIP_PATH" Dockerfile server.py requirements.txt)

echo "==> Uploading to s3://$BUCKET_NAME/microvm-poc.zip"
aws s3 cp "$ZIP_PATH" "s3://$BUCKET_NAME/microvm-poc.zip" --region "$REGION"

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
BUILD_ROLE_ARN="arn:aws:iam::${ACCOUNT_ID}:role/${ROLE_NAME}"
BASE_IMAGE_ARN="arn:aws:lambda:${REGION}:aws:microvm-image:al2023-1"

echo "==> Checking if MicroVM Image '$IMAGE_NAME' already exists in region $REGION..."
EXISTING_INFO="$(aws lambda-microvms list-microvm-images \
  --region "$REGION" \
  --name-filter "$IMAGE_NAME" \
  --query "items[?name=='${IMAGE_NAME}'] | [0].[imageArn,state]" \
  --output text)"

EXISTING_ARN="$(awk '{print $1}' <<< "$EXISTING_INFO")"
EXISTING_STATE="$(awk '{print $2}' <<< "$EXISTING_INFO")"

if [[ -z "$EXISTING_ARN" || "$EXISTING_ARN" == "None" ]]; then
  echo "==> Creating MicroVM Image '$IMAGE_NAME' in region $REGION..."
  IMAGE_ARN="$(aws lambda-microvms create-microvm-image \
    --region "$REGION" \
    --name "$IMAGE_NAME" \
    --code-artifact "uri=s3://${BUCKET_NAME}/microvm-poc.zip" \
    --base-image-arn "$BASE_IMAGE_ARN" \
    --build-role-arn "$BUILD_ROLE_ARN" \
    --query 'imageArn' \
    --output text)"
elif [[ "$EXISTING_STATE" == "CREATING" || "$EXISTING_STATE" == "UPDATING" ]]; then
  echo "==> Image '$IMAGE_NAME' is currently $EXISTING_STATE; waiting for completion..."
  IMAGE_ARN="$EXISTING_ARN"
else
  echo "==> Image '$IMAGE_NAME' already exists (state=$EXISTING_STATE). Updating to trigger new build..."
  IMAGE_ARN="$EXISTING_ARN"
  aws lambda-microvms update-microvm-image \
    --region "$REGION" \
    --image-identifier "$IMAGE_ARN" \
    --code-artifact "uri=s3://${BUCKET_NAME}/microvm-poc.zip" \
    --base-image-arn "$BASE_IMAGE_ARN" \
    --build-role-arn "$BUILD_ROLE_ARN" >/dev/null
fi

echo "    Image ARN: $IMAGE_ARN"
echo "==> Waiting for image build to complete..."
while true; do
  STATE="$(aws lambda-microvms get-microvm-image \
    --region "$REGION" \
    --image-identifier "$IMAGE_ARN" \
    --query 'state' \
    --output text)"
  echo "    state=$STATE"
  if [[ "$STATE" == "CREATED" || "$STATE" == "UPDATED" ]]; then
    echo "Image '$IMAGE_NAME' is ready! ($IMAGE_ARN)"
    break
  elif [[ "$STATE" == "CREATE_FAILED" || "$STATE" == "UPDATE_FAILED" || "$STATE" == "FAILED" ]]; then
    echo "ERROR: Image build failed (state=$STATE)."
    aws lambda-microvms get-microvm-image --region "$REGION" --image-identifier "$IMAGE_ARN"
    exit 1
  fi
  sleep 5
done
