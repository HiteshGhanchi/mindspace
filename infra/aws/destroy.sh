#!/usr/bin/env bash
# Removes everything infra/aws/up.sh created (and only that). --dry-run lists without deleting.
. "$(dirname "$0")/common.sh"
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1
run() { if [ $DRY = 1 ]; then echo "would: $*"; else "$@"; fi; }

for b in $BUCKETS; do
  if aws s3api head-bucket --bucket "$b" 2>/dev/null; then
    echo "bucket $b: $(aws s3 ls "s3://$b" --recursive --summarize | tail -2 | tr '\n' ' ')"
    run aws s3 rm "s3://$b" --recursive --quiet
    run aws s3api delete-bucket --bucket "$b"
  fi
done
for q in $QUEUES; do for n in "$PREFIX-$q" "$PREFIX-$q-dlq"; do
  if url=$(aws sqs get-queue-url --queue-name "$n" --query QueueUrl --output text 2>/dev/null); then run aws sqs delete-queue --queue-url "$url"; echo "queue $n"; fi
done; done
for p in $PARAMS; do aws ssm get-parameter --name /$PREFIX/$p >/dev/null 2>&1 && { run aws ssm delete-parameter --name /$PREFIX/$p; echo "param /$PREFIX/$p"; }; done
aws budgets describe-budget --account-id "$ACCOUNT" --budget-name mindmap-monthly >/dev/null 2>&1 && { run aws budgets delete-budget --account-id "$ACCOUNT" --budget-name mindmap-monthly; echo "budget mindmap-monthly"; }
[ $DRY = 1 ] && echo "dry run: nothing deleted" || echo "destroyed"
