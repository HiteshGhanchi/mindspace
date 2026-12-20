# Shared by every infra/aws script. Source it; do not run it.
# Refuses to run against the wrong account: only the 'mindmap' profile in the expected account is accepted.
set -euo pipefail
export AWS_PROFILE=mindmap
export AWS_REGION=${AWS_REGION:-ap-south-1}
export AWS_DEFAULT_REGION=$AWS_REGION
export AWS_PAGER=""
EXPECTED_ACCOUNT=200184258798
BUDGET_EMAIL=${BUDGET_EMAIL:-hiteshghanchi87@gmail.com}
BUDGET_USD=10
PREFIX=mindmap
TAGS_S3='TagSet=[{Key=project,Value=student-mindmap}]'

ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
if [ "$ACCOUNT" != "$EXPECTED_ACCOUNT" ]; then
  echo "REFUSING: profile 'mindmap' is account $ACCOUNT, expected $EXPECTED_ACCOUNT" >&2; exit 1
fi
BUCKETS="$PREFIX-$ACCOUNT-telemetry $PREFIX-$ACCOUNT-photos $PREFIX-$ACCOUNT-batch"
QUEUES="chunk photo prompt insight strategy"
PARAMS="database-url anthropic-api-key gemini-api-key demo-code"
echo "account $ACCOUNT, region $AWS_REGION, profile $AWS_PROFILE"
