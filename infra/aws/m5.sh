#!/usr/bin/env bash
# M5: Step Functions state machine for the analysis pipeline. Run after m3.sh. Idempotent.
#   infra/aws/m5.sh            create/update the role and the state machine, then redeploy the Lambdas so the API knows the machine
#   infra/aws/m5.sh --seed     also run the pipeline for the seeded tests GT1, GT2, HW1, GT3 (recorded AI) and wait for it
. "$(dirname "$0")/common.sh"
cd "$(dirname "$0")/../.."
SFN_ROLE=$PREFIX-sfn-role; NAME=$PREFIX-pipeline

echo "== stage Lambda + API (m3.sh deploys mindmap-stage too)"; infra/aws/m3.sh | grep -E "created|updated|api  "
STAGE_ARN=arn:aws:lambda:$AWS_REGION:$ACCOUNT:function:$PREFIX-stage

echo "== role for Step Functions"
if ! aws iam get-role --role-name $SFN_ROLE >/dev/null 2>&1; then
  aws iam create-role --role-name $SFN_ROLE --tags Key=project,Value=student-mindmap --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"states.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
  echo "created $SFN_ROLE"; sleep 10; fi
aws iam put-role-policy --role-name $SFN_ROLE --policy-name invoke-stage --policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"lambda:InvokeFunction\",\"Resource\":[\"$STAGE_ARN\",\"$STAGE_ARN:*\"]}]}"

echo "== state machine"
python3 infra/aws/statemachine.py "$STAGE_ARN" > /tmp/mm-sm.json
SM_ARN=$(aws stepfunctions list-state-machines --query "stateMachines[?name=='$NAME'].stateMachineArn | [0]" --output text)
if [ "$SM_ARN" = "None" ] || [ -z "$SM_ARN" ]; then
  SM_ARN=$(aws stepfunctions create-state-machine --name $NAME --type STANDARD --role-arn arn:aws:iam::$ACCOUNT:role/$SFN_ROLE --definition file:///tmp/mm-sm.json --tags key=project,value=student-mindmap --query stateMachineArn --output text)
  echo "created $SM_ARN"
else
  aws stepfunctions update-state-machine --state-machine-arn "$SM_ARN" --definition file:///tmp/mm-sm.json --role-arn arn:aws:iam::$ACCOUNT:role/$SFN_ROLE >/dev/null; echo "updated $SM_ARN"
fi
rm -f /tmp/mm-sm.json
echo "STATE_MACHINE_ARN=$SM_ARN" >> infra/aws/outputs.env

echo "== redeploy Lambdas so the API gets STATE_MACHINE_ARN"; infra/aws/m3.sh | grep -E "updated|api  "

if [ "${1:-}" = "--seed" ]; then
  echo "== run the pipeline for the seeded tests (recorded AI), in order"
  EX=$(aws stepfunctions start-execution --state-machine-arn "$SM_ARN" --name "seed-$(date +%s)" \
    --input '{"tests":["GT1","GT2","HW1","GT3"],"attempt_ids":null,"students":null,"strategy_test":"GT4","provider":"recorded"}' --query executionArn --output text)
  echo "execution $EX"
  echo "console: https://$AWS_REGION.console.aws.amazon.com/states/home?region=$AWS_REGION#/v2/executions/details/$EX"
  while :; do st=$(aws stepfunctions describe-execution --execution-arn "$EX" --query status --output text); echo "  $(date +%T) $st"; [ "$st" != RUNNING ] && break; sleep 20; done
fi
