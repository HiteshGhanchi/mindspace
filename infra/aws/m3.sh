#!/usr/bin/env bash
# M3: Lambdas (API, event writer, photo intake), SQS triggers, S3 -> SQS notifications, API Gateway HTTP API. Idempotent.
. "$(dirname "$0")/common.sh"
cd "$(dirname "$0")/../.."
FN_STAGE=$PREFIX-stage; FN_API=$PREFIX-api; FN_EW=$PREFIX-event-writer; FN_PI=$PREFIX-photo-intake; ROLE=$PREFIX-lambda-role
TEL=$PREFIX-$ACCOUNT-telemetry; PHO=$PREFIX-$ACCOUNT-photos; ART=$PREFIX-$ACCOUNT-batch
WEB_ORIGINS=${WEB_ORIGINS:-http://localhost:5173,http://127.0.0.1:5173}
qarn() { aws sqs get-queue-attributes --queue-url "$(aws sqs get-queue-url --queue-name "$1" --query QueueUrl --output text)" --attribute-names QueueArn --query Attributes.QueueArn --output text; }

echo "== build"; infra/aws/build_lambda.sh | tail -1
KEY=artifacts/lambda-$(date +%Y%m%d%H%M%S).zip
aws s3 cp dist/lambda.zip "s3://$ART/$KEY" --only-show-errors; echo "uploaded s3://$ART/$KEY"

echo "== IAM role"
if ! aws iam get-role --role-name $ROLE >/dev/null 2>&1; then
  aws iam create-role --role-name $ROLE --tags Key=project,Value=student-mindmap --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
  echo "created $ROLE; waiting for it to propagate"; sleep 12; fi
aws iam attach-role-policy --role-name $ROLE --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
aws iam put-role-policy --role-name $ROLE --policy-name mindmap-access --policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[
 {\"Effect\":\"Allow\",\"Action\":[\"s3:GetObject\",\"s3:PutObject\",\"s3:ListBucket\"],\"Resource\":[\"arn:aws:s3:::$TEL\",\"arn:aws:s3:::$TEL/*\",\"arn:aws:s3:::$PHO\",\"arn:aws:s3:::$PHO/*\",\"arn:aws:s3:::$ART\",\"arn:aws:s3:::$ART/*\"]},
 {\"Effect\":\"Allow\",\"Action\":[\"sqs:ReceiveMessage\",\"sqs:DeleteMessage\",\"sqs:GetQueueAttributes\",\"sqs:GetQueueUrl\",\"sqs:SendMessage\"],\"Resource\":\"arn:aws:sqs:$AWS_REGION:$ACCOUNT:$PREFIX-*\"},
 {\"Effect\":\"Allow\",\"Action\":[\"states:StartExecution\",\"states:DescribeExecution\"],\"Resource\":[\"arn:aws:states:$AWS_REGION:$ACCOUNT:stateMachine:$PREFIX-pipeline\",\"arn:aws:states:$AWS_REGION:$ACCOUNT:execution:$PREFIX-pipeline:*\"]},
 {\"Effect\":\"Allow\",\"Action\":\"ssm:GetParameter\",\"Resource\":\"arn:aws:ssm:$AWS_REGION:$ACCOUNT:parameter/$PREFIX/*\"}]}"
ROLE_ARN=arn:aws:iam::$ACCOUNT:role/$ROLE

echo "== Lambda functions"
SM_ARN=$(aws stepfunctions list-state-machines --query "stateMachines[?name=='$PREFIX-pipeline'].stateMachineArn | [0]" --output text 2>/dev/null); [ "$SM_ARN" = "None" ] && SM_ARN=""
ENVV="Variables={STATE_MACHINE_ARN=$SM_ARN,ENV=cloud,DATABASE_URL_SSM=/$PREFIX/database-url,DEMO_CODE_SSM=/$PREFIX/demo-code,ANTHROPIC_API_KEY_SSM=/$PREFIX/anthropic-api-key,AI_PROVIDER=claude,AI_MODE=live,S3_BUCKET_TELEMETRY=$TEL,S3_BUCKET_PHOTOS=$PHO,SQS_CHUNK_QUEUE=$PREFIX-chunk,SQS_PHOTO_QUEUE=$PREFIX-photo,SQS_CHUNK_DLQ=$PREFIX-chunk-dlq,SQS_PHOTO_DLQ=$PREFIX-photo-dlq,WEB_ORIGINS=\"$WEB_ORIGINS\"}"
deploy_fn() {  # name handler memory timeout
  if aws lambda get-function --function-name "$1" >/dev/null 2>&1; then
    aws lambda update-function-code --function-name "$1" --s3-bucket $ART --s3-key $KEY >/dev/null
    aws lambda wait function-updated --function-name "$1"
    aws lambda update-function-configuration --function-name "$1" --handler "$2" --memory-size "$3" --timeout "$4" --environment "$ENVV" >/dev/null
    echo "updated $1"
  else
    aws lambda create-function --function-name "$1" --runtime python3.12 --architectures x86_64 --role $ROLE_ARN --handler "$2" \
      --memory-size "$3" --timeout "$4" --code S3Bucket=$ART,S3Key=$KEY --environment "$ENVV" --tags project=student-mindmap >/dev/null
    echo "created $1"
  fi
  aws lambda wait function-active-v2 --function-name "$1" 2>/dev/null || aws lambda wait function-active --function-name "$1"
  aws logs create-log-group --log-group-name "/aws/lambda/$1" 2>/dev/null || true
  aws logs put-retention-policy --log-group-name "/aws/lambda/$1" --retention-in-days 14
}
deploy_fn $FN_API handlers.api.handler 512 29
deploy_fn $FN_STAGE handlers.stage.handler 1024 300
deploy_fn $FN_EW  handlers.event_writer.handler 512 60
deploy_fn $FN_PI  handlers.photo_intake.handler 1024 60

echo "== SQS triggers (concurrency cap on the trigger: the account only allows 10 concurrent Lambdas in total)"
map() {  # function queue max_concurrency
  arn=$(qarn "$2")
  if [ -z "$(aws lambda list-event-source-mappings --function-name "$1" --event-source-arn "$arn" --query 'EventSourceMappings[0].UUID' --output text | grep -v None)" ]; then
    aws lambda create-event-source-mapping --function-name "$1" --event-source-arn "$arn" --batch-size 10 --maximum-batching-window-in-seconds 1 \
      --function-response-types ReportBatchItemFailures --scaling-config MaximumConcurrency=$3 >/dev/null; echo "trigger $2 -> $1 (max $3 concurrent)"
  else echo "exists  trigger $2 -> $1"; fi
}
map $FN_EW $PREFIX-chunk 5
map $FN_PI $PREFIX-photo 3

echo "== S3 -> SQS notifications"
allow() {  # queue bucket
  q=$(aws sqs get-queue-url --queue-name "$1" --query QueueUrl --output text); arn=$(qarn "$1")
  python3 - "$arn" "$2" "$ACCOUNT" > /tmp/mm-qpol.json <<'PY'
import json,sys
arn,bucket,acct=sys.argv[1:]
print(json.dumps({"Policy":json.dumps({"Version":"2012-10-17","Statement":[{"Sid":"s3","Effect":"Allow","Principal":{"Service":"s3.amazonaws.com"},"Action":"sqs:SendMessage","Resource":arn,"Condition":{"ArnLike":{"aws:SourceArn":f"arn:aws:s3:::{bucket}"},"StringEquals":{"aws:SourceAccount":acct}}}]})}))
PY
  aws sqs set-queue-attributes --queue-url "$q" --attributes file:///tmp/mm-qpol.json
}
notify() {  # bucket queue
  aws s3api put-bucket-notification-configuration --bucket "$1" --notification-configuration "{\"QueueConfigurations\":[{\"Id\":\"to-$2\",\"QueueArn\":\"$(qarn "$2")\",\"Events\":[\"s3:ObjectCreated:*\"]}]}"
  echo "notify  $1 -> $2"
}
allow $PREFIX-chunk $TEL; allow $PREFIX-photo $PHO; rm -f /tmp/mm-qpol.json
notify $TEL $PREFIX-chunk; notify $PHO $PREFIX-photo

echo "== API Gateway (HTTP API)"
API_ID=$(aws apigatewayv2 get-apis --query "Items[?Name=='$PREFIX-api'].ApiId | [0]" --output text)
if [ "$API_ID" = "None" ] || [ -z "$API_ID" ]; then
  API_ID=$(aws apigatewayv2 create-api --name $PREFIX-api --protocol-type HTTP --target "arn:aws:lambda:$AWS_REGION:$ACCOUNT:function:$FN_API" --tags project=student-mindmap --query ApiId --output text)
  echo "created api $API_ID"
fi
aws lambda add-permission --function-name $FN_API --statement-id apigw --action lambda:InvokeFunction --principal apigateway.amazonaws.com \
  --source-arn "arn:aws:execute-api:$AWS_REGION:$ACCOUNT:$API_ID/*/*" >/dev/null 2>&1 || true
aws apigatewayv2 update-stage --api-id "$API_ID" --stage-name '$default' --default-route-settings ThrottlingBurstLimit=20,ThrottlingRateLimit=10 >/dev/null
URL=$(aws apigatewayv2 get-api --api-id "$API_ID" --query ApiEndpoint --output text)
{ echo "API_BASE=$URL"; [ -n "$SM_ARN" ] && echo "STATE_MACHINE_ARN=$SM_ARN"; } > infra/aws/outputs.env
echo "api     $URL (throttled to 10 req/s, burst 20)"; echo "done"
