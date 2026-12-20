"""S3 client (MinIO locally, S3 in production)."""
from __future__ import annotations

from functools import lru_cache

import boto3
from botocore.config import Config

from .settings import settings


@lru_cache(maxsize=1)
def client():
    """MinIO locally (explicit endpoint and keys); real S3 in the cloud (default credential chain: AWS_PROFILE or the Lambda role)."""
    s = settings()
    cfg = Config(signature_version="s3v4", max_pool_connections=32, s3={"addressing_style": "path" if s.s3_endpoint else "virtual"})
    if s.s3_endpoint:
        return boto3.client("s3", endpoint_url=s.s3_endpoint, aws_access_key_id=s.s3_access_key,
                            aws_secret_access_key=s.s3_secret_key, region_name="us-east-1", config=cfg)
    return boto3.client("s3", region_name=s.aws_region, config=cfg)


def presign_put(key: str, bucket: str | None = None, expires: int = 900) -> str:
    return client().generate_presigned_url(
        "put_object", Params={"Bucket": bucket or settings().s3_bucket_telemetry, "Key": key},
        ExpiresIn=expires)


def put_bytes(key: str, data: bytes, bucket: str | None = None) -> None:
    client().put_object(Bucket=bucket or settings().s3_bucket_telemetry, Key=key, Body=data)


def get_bytes(key: str, bucket: str | None = None) -> bytes:
    return client().get_object(Bucket=bucket or settings().s3_bucket_telemetry, Key=key)["Body"].read()


def list_objects(prefix: str = "", bucket: str | None = None) -> list[dict]:
    c, out = client(), []
    for page in c.get_paginator("list_objects_v2").paginate(Bucket=bucket or settings().s3_bucket_telemetry, Prefix=prefix):
        out += page.get("Contents", [])
    return out


def delete_prefix(prefix: str, bucket: str | None = None) -> int:
    objs = list_objects(prefix, bucket)
    for o in objs:
        client().delete_object(Bucket=bucket or settings().s3_bucket_telemetry, Key=o["Key"])
    return len(objs)


def presign_get(key: str, bucket: str | None = None, expires: int = 900) -> str:
    return client().generate_presigned_url(
        "get_object", Params={"Bucket": bucket or settings().s3_bucket_telemetry, "Key": key}, ExpiresIn=expires)
