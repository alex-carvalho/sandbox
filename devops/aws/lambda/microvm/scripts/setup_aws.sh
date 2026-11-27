#!/usr/bin/env bash
set -euo pipefail

REGION="${1:-us-east-1}"
BUCKET_NAME="${2:-poc-lamba-microvm-25-11-26}"
ROLE_NAME="${3:-MicrovmBuildRole}"

if [[ -z "$BUCKET_NAME" ]]; then
  echo "Usage: $0 <region> <bucket-name> [role-name]"
  echo "Example: $0 us-east-1 my-microvm-poc-bucket MicrovmBuildRole"
  exit 1
fi

echo "==> Checking AWS CLI..."
aws --version

if ! aws lambda-microvms help >/dev/null 2>&1; then
  echo ""
  echo "ERROR: 'aws lambda-microvms' subcommand is not available in this AWS CLI version."
  echo "AWS CLI >= 2.39.6 is required."
  echo "To upgrade on macOS: brew upgrade awscli"
  exit 1
fi

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
echo "==> AWS Account: $ACCOUNT_ID | Region: $REGION"

echo "==> Checking/creating S3 bucket: $BUCKET_NAME"
if aws s3api head-bucket --bucket "$BUCKET_NAME" --region "$REGION" 2>/dev/null; then
  echo "    Bucket already exists."
else
  if [[ "$REGION" == "us-east-1" ]]; then
    aws s3api create-bucket --bucket "$BUCKET_NAME" --region "$REGION"
  else
    aws s3api create-bucket \
      --bucket "$BUCKET_NAME" \
      --region "$REGION" \
      --create-bucket-configuration LocationConstraint="$REGION"
  fi
  echo "    Bucket created."
fi

echo "==> Checking/creating IAM Role: $ROLE_NAME"
TRUST_POLICY='{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": { "Service": "lambda.amazonaws.com" },
      "Action": "sts:AssumeRole"
    }
  ]
}'

if aws iam get-role --role-name "$ROLE_NAME" >/dev/null 2>&1; then
  echo "    Role already exists."
else
  aws iam create-role \
    --role-name "$ROLE_NAME" \
    --assume-role-policy-document "$TRUST_POLICY" >/dev/null
  echo "    Role created."
fi

INLINE_POLICY=$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "s3:GetObject",
        "s3:GetObjectVersion"
      ],
      "Resource": "arn:aws:s3:::${BUCKET_NAME}/*"
    },
    {
      "Effect": "Allow",
      "Action": [
        "logs:CreateLogGroup",
        "logs:CreateLogStream",
        "logs:PutLogEvents"
      ],
      "Resource": "*"
    }
  ]
}
EOF
)

aws iam put-role-policy \
  --role-name "$ROLE_NAME" \
  --policy-name "MicrovmBuildPolicy" \
  --policy-document "$INLINE_POLICY"

echo ""
echo "Setup complete!"
echo "  Bucket:     s3://$BUCKET_NAME"
echo "  Build Role: arn:aws:iam::${ACCOUNT_ID}:role/${ROLE_NAME}"
