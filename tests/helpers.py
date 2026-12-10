from __future__ import annotations


def check(report: dict, code: str) -> dict:
    for item in report["checks"]:
        if item["code"] == code:
            return item
    raise AssertionError(f"报告缺少检查项: {code}")


def statuses(report: dict) -> dict[str, str]:
    return {item["code"]: item["status"] for item in report["checks"]}
