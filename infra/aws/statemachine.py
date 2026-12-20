"""Amazon States Language definition of the analysis pipeline (plays Argo Workflows).

  python infra/aws/statemachine.py <stage-lambda-arn>   -> prints the JSON definition

Input:  {"tests": ["GT1", ...], "attempt_ids": null | [ids], "provider": "recorded"|"claude",
         "strategy_test": "GT4" | null, "students": null | [ids]}
Tests run one after another (a student's tests must be applied in order). Inside a test: plan -> bundles of 100 (Map, parallel)
-> barriers S2 and S5 are single Tasks that start only after every bundle of the previous Map has finished.
"""
from __future__ import annotations

import json
import sys

RETRY = [
    {"ErrorEquals": ["Lambda.ServiceException", "Lambda.AWSLambdaException", "Lambda.SdkClientException", "Lambda.TooManyRequestsException"],
     "IntervalSeconds": 3, "BackoffRate": 2.0, "MaxAttempts": 6},
    {"ErrorEquals": ["States.TaskFailed"], "IntervalSeconds": 5, "BackoffRate": 2.0, "MaxAttempts": 2},
]
MAP_CONCURRENCY = 2          # the account allows 10 concurrent Lambdas in total (workers share it)
PER_TEST = [  # (state name, stage, kind) kind: map = one Lambda per bundle, task = single job (barrier)
    ("S1 facts", "s1_facts", "map"), ("S2 class stats (barrier)", "s2_class_stats", "task"), ("S3 triage", "s3_triage", "map"),
    ("S4 AI ruling", "s4_ruling", "map"), ("S5 approach timing (barrier)", "s5_approach", "task"), ("S6 question cards", "s6_cards", "map"),
    ("Layer 2 summary", "l2_summary", "map"), ("Layer 2 AI insight", "l2_insight", "map"), ("Layer 3 profile", "l3_profile", "map"),
]
COMMON = {"test_id.$": "$.test_id", "provider.$": "$.provider", "track.$": "$.track"}


def invoke(arn: str, payload: dict) -> dict:
    return {"Type": "Task", "Resource": "arn:aws:states:::lambda:invoke", "TimeoutSeconds": 300, "Retry": RETRY,
            "Parameters": {"FunctionName": arn, "Payload": payload}, "ResultSelector": {"result.$": "$.Payload"}}


def build(arn: str) -> dict:
    inner: dict = {}
    names = ["Plan bundles"] + [n for n, _, _ in PER_TEST] + ["Mark analysed"]
    inner["Plan bundles"] = {**invoke(arn, {"stage": "plan", "test_id.$": "$.test_id", "attempt_ids.$": "$.attempt_ids"}),
                             "ResultSelector": {"bundles.$": "$.Payload.bundles", "n_attempts.$": "$.Payload.n_attempts"},
                             "ResultPath": "$.plan", "Next": names[1]}
    for i, (name, stage, kind) in enumerate(PER_TEST):
        nxt = names[i + 2]
        if kind == "map":
            inner[name] = {"Type": "Map", "ItemsPath": "$.plan.bundles", "MaxConcurrency": MAP_CONCURRENCY, "ResultPath": None,
                           "ItemSelector": {"stage": stage, "attempt_ids.$": "$$.Map.Item.Value", **COMMON},
                           "ItemProcessor": {"ProcessorConfig": {"Mode": "INLINE"}, "StartAt": f"{stage}",
                                             "States": {stage: {**invoke(arn, {"stage.$": "$.stage", "test_id.$": "$.test_id", "attempt_ids.$": "$.attempt_ids",
                                                                               "provider.$": "$.provider", "track.$": "$.track"}), "End": True}}},
                           "Next": nxt}
        else:
            inner[name] = {**invoke(arn, {"stage": stage, "test_id.$": "$.test_id", "provider.$": "$.provider", "track.$": "$.track"}),
                           "ResultPath": None, "Next": nxt}
    inner["Mark analysed"] = {**invoke(arn, {"stage": "finish", "track.$": "$.track"}), "ResultPath": None, "End": True}
    return {
        "Comment": "Student Mindmap analysis pipeline: S1..S6, Layer 2, Layer 3, then the pre-exam strategy",
        "StartAt": "Run tests in order",
        "States": {
            "Run tests in order": {
                "Type": "Map", "ItemsPath": "$.tests", "MaxConcurrency": 1, "ResultPath": None,
                "ItemSelector": {"test_id.$": "$$.Map.Item.Value", "attempt_ids.$": "$.attempt_ids", "provider.$": "$.provider", "track.$": "$.attempt_ids"},
                "ItemProcessor": {"ProcessorConfig": {"Mode": "INLINE"}, "StartAt": "Plan bundles", "States": inner},
                "Catch": [{"ErrorEquals": ["States.ALL"], "ResultPath": "$.error", "Next": "Mark failed"}],
                "Next": "Strategy wanted?"},
            "Strategy wanted?": {"Type": "Choice", "Choices": [{"Variable": "$.strategy_test", "IsPresent": True, "Next": "Pre-exam strategy"}], "Default": "Done"},
            "Pre-exam strategy": {**invoke(arn, {"stage": "strategy", "strategy_test.$": "$.strategy_test", "students.$": "$.students",
                                                  "provider.$": "$.provider", "track.$": "$.attempt_ids"}),
                                  "ResultPath": None, "Catch": [{"ErrorEquals": ["States.ALL"], "ResultPath": "$.error", "Next": "Mark failed"}], "Next": "Mark all analysed"},
            "Mark all analysed": {**invoke(arn, {"stage": "finish", "track.$": "$.attempt_ids"}), "ResultPath": None, "Next": "Done"},
            "Mark failed": {**invoke(arn, {"stage": "fail", "track.$": "$.attempt_ids", "error.$": "$.error"}), "ResultPath": None, "Next": "Failed"},
            "Done": {"Type": "Succeed"},
            "Failed": {"Type": "Fail", "Error": "PipelineFailed", "Cause": "a stage failed; see the progress detail"},
        },
    }


if __name__ == "__main__":
    print(json.dumps(build(sys.argv[1] if len(sys.argv) > 1 else "arn:aws:lambda:ap-south-1:000000000000:function:mindmap-stage"), indent=1))
