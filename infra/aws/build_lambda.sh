#!/usr/bin/env bash
# Build dist/lambda.zip: Linux x86_64 / Python 3.12 wheels + our code. One package, three entry points.
set -euo pipefail
cd "$(dirname "$0")/../.."
rm -rf dist/lambda dist/lambda.zip && mkdir -p dist/lambda
.venv/bin/pip install -q --target dist/lambda --platform manylinux2014_x86_64 --python-version 3.12 --implementation cp \
  --only-binary=:all: --upgrade -r infra/lambda-requirements.txt
cp -r mindmap handlers config db dist/lambda/
cp -r fixtures dist/lambda/ && rm -rf dist/lambda/fixtures/raw      # recorded AI replies for the seeded students
mkdir -p dist/lambda/docs && cp docs/token_proof.json docs/token_chart.png dist/lambda/docs/     # the How-it-works page reads these
cp -r seed dist/lambda/          # only seed.catalog is imported (approach definitions for the demo test)
find dist/lambda -name __pycache__ -prune -exec rm -rf {} + ; find dist/lambda -name "*.dist-info" -prune -exec rm -rf {} +
rm -rf dist/lambda/seed/out dist/lambda/boto3* dist/lambda/botocore* dist/lambda/bin
(cd dist/lambda && python3 -m zipfile -c ../lambda.zip . >/dev/null)
echo "unzipped $(du -sm dist/lambda | cut -f1) MB, zip $(du -m dist/lambda.zip | cut -f1) MB (limits: 250 unzipped, 50 direct upload)"
