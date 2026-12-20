#!/usr/bin/env bash
# Removes everything infra/aws/up.sh created (and only that). --dry-run lists without deleting.
. "$(dirname "$0")/common.sh"
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1
run() { if [ $DRY = 1 ]; then echo "would: $*"; else "$@"; fi; }

# M3 resources first (functions and triggers before the queues and buckets they use)
SM=$(aws stepfunctions list-state-machines --query "stateMachines[?name=='$PREFIX-pipeline'].stateMachineArn | [0]" --output text 2>/dev/null || true)
[ -n "$SM" ] && [ "$SM" != "None" ] && { run aws stepfunctions delete-state-machine --state-machine-arn "$SM"; echo "state machine $PREFIX-pipeline"; }
if aws iam get-role --role-name $PREFIX-sfn-role >/dev/null 2>&1; then
  run aws iam delete-role-policy --role-name $PREFIX-sfn-role --policy-name invoke-stage; run aws iam delete-role --role-name $PREFIX-sfn-role; echo "role $PREFIX-sfn-role"; fi
API_ID=$(aws apigatewayv2 get-apis --query "Items[?Name=='$PREFIX-api'].ApiId | [0]" --output text 2>/dev/null || true)
[ -n "$API_ID" ] && [ "$API_ID" != "None" ] && { run aws apigatewayv2 delete-api --api-id "$API_ID"; echo "api $API_ID"; }
for fn in $PREFIX-api $PREFIX-stage $PREFIX-event-writer $PREFIX-photo-intake; do
  if aws lambda get-function --function-name $fn >/dev/null 2>&1; then
    for u in $(aws lambda list-event-source-mappings --function-name $fn --query 'EventSourceMappings[].UUID' --output text); do run aws lambda delete-event-source-mapping --uuid $u >/dev/null; done
    run aws lambda delete-function --function-name $fn; echo "function $fn"
  fi
  aws logs describe-log-groups --log-group-name-prefix /aws/lambda/$fn --query 'logGroups[0].logGroupName' --output text 2>/dev/null | grep -q lambda && { run aws logs delete-log-group --log-group-name /aws/lambda/$fn; }
done
if aws iam get-role --role-name $PREFIX-lambda-role >/dev/null 2>&1; then
  run aws iam detach-role-policy --role-name $PREFIX-lambda-role --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
  run aws iam delete-role-policy --role-name $PREFIX-lambda-role --policy-name mindmap-access
  run aws iam delete-role --role-name $PREFIX-lambda-role; echo "role $PREFIX-lambda-role"
fi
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
