#!/usr/bin/env bash
# M1: S3 buckets, SQS queues (+DLQs), SSM parameters, $10 budget. Idempotent: safe to run again.
. "$(dirname "$0")/common.sh"
ROOT=$(cd "$(dirname "$0")/../.." && pwd)

echo "== S3"
for b in $BUCKETS; do
  if aws s3api head-bucket --bucket "$b" 2>/dev/null; then echo "exists  $b"; else
    aws s3api create-bucket --bucket "$b" --create-bucket-configuration LocationConstraint=$AWS_REGION >/dev/null; echo "created $b"; fi
  aws s3api put-public-access-block --bucket "$b" --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
  aws s3api put-bucket-encryption --bucket "$b" --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
  aws s3api put-bucket-tagging --bucket "$b" --tagging "$TAGS_S3"
  days=30; case $b in *-batch) days=7;; esac
  aws s3api put-bucket-lifecycle-configuration --bucket "$b" --lifecycle-configuration "{\"Rules\":[{\"ID\":\"expire\",\"Status\":\"Enabled\",\"Filter\":{},\"Expiration\":{\"Days\":$days},\"AbortIncompleteMultipartUpload\":{\"DaysAfterInitiation\":1}}]}"
  case $b in *-telemetry|*-photos)
    origins=$(python3 -c "import json,sys; print(json.dumps(sys.argv[1].split(',')))" "$WEB_ORIGINS")
    aws s3api put-bucket-cors --bucket "$b" --cors-configuration "{\"CORSRules\":[{\"AllowedOrigins\":$origins,\"AllowedMethods\":[\"PUT\",\"POST\",\"GET\",\"HEAD\"],\"AllowedHeaders\":[\"*\"],\"ExposeHeaders\":[\"ETag\"],\"MaxAgeSeconds\":3000}]}";; esac
done

echo "== SQS"
for q in $QUEUES; do
  aws sqs create-queue --queue-name "$PREFIX-$q-dlq" --attributes MessageRetentionPeriod=1209600 --tags project=student-mindmap >/dev/null
  dlq_url=$(aws sqs get-queue-url --queue-name "$PREFIX-$q-dlq" --query QueueUrl --output text)
  dlq_arn=$(aws sqs get-queue-attributes --queue-url "$dlq_url" --attribute-names QueueArn --query Attributes.QueueArn --output text)
  python3 - "$dlq_arn" > /tmp/mm-attrs.json <<'PY'
import json,sys
print(json.dumps({"VisibilityTimeout":"120","MessageRetentionPeriod":"345600","RedrivePolicy":json.dumps({"deadLetterTargetArn":sys.argv[1],"maxReceiveCount":"5"})}))
PY
  aws sqs create-queue --queue-name "$PREFIX-$q" --attributes file:///tmp/mm-attrs.json --tags project=student-mindmap >/dev/null
  aws sqs set-queue-attributes --queue-url "$(aws sqs get-queue-url --queue-name "$PREFIX-$q" --query QueueUrl --output text)" --attributes file:///tmp/mm-attrs.json
  echo "ready   $PREFIX-$q (+ dlq, maxReceiveCount 5)"
done
rm -f /tmp/mm-attrs.json

echo "== SSM (SecureString)"
dburl=$(grep '^DATABASE_URL=' "$ROOT/.env.cloud" 2>/dev/null | tail -1 | cut -d= -f2-)     # the CLOUD file; never .env (that one is local)
for p in $PARAMS; do
  name=/$PREFIX/$p
  cur=$(aws ssm get-parameter --name "$name" --with-decryption --query Parameter.Value --output text 2>/dev/null || true)
  if [ -n "$cur" ] && [ "$cur" != "unset" ]; then echo "kept    $name (already set)"; continue; fi     # never overwrite a real value
  if [ "$p" = database-url ] && [ -n "$dburl" ]; then val="$dburl"; else val="unset"; fi
  aws ssm put-parameter --name "$name" --type SecureString --value "$val" --overwrite >/dev/null
  echo "stored  $name"
done

echo "== Budget"
if aws budgets describe-budget --account-id "$ACCOUNT" --budget-name mindmap-monthly >/dev/null 2>&1; then echo "exists  mindmap-monthly"; else
  aws budgets create-budget --account-id "$ACCOUNT" \
    --budget "{\"BudgetName\":\"mindmap-monthly\",\"BudgetLimit\":{\"Amount\":\"$BUDGET_USD\",\"Unit\":\"USD\"},\"TimeUnit\":\"MONTHLY\",\"BudgetType\":\"COST\"}" \
    --notifications-with-subscribers "[{\"Notification\":{\"NotificationType\":\"ACTUAL\",\"ComparisonOperator\":\"GREATER_THAN\",\"Threshold\":80,\"ThresholdType\":\"PERCENTAGE\"},\"Subscribers\":[{\"SubscriptionType\":\"EMAIL\",\"Address\":\"$BUDGET_EMAIL\"}]},{\"Notification\":{\"NotificationType\":\"FORECASTED\",\"ComparisonOperator\":\"GREATER_THAN\",\"Threshold\":100,\"ThresholdType\":\"PERCENTAGE\"},\"Subscribers\":[{\"SubscriptionType\":\"EMAIL\",\"Address\":\"$BUDGET_EMAIL\"}]}]"
  echo "created mindmap-monthly ($BUDGET_USD USD, alerts at 80% actual and 100% forecast)"; fi
echo "done"
