"""Optional SNS email notifications for new dashboard alerts."""
import os

import boto3


def publish_alert(job: int, summary: str) -> bool:
    topic = os.getenv("PULSE_SNS_TOPIC_ARN", "").strip()
    if not topic:
        return False
    if not topic.startswith("arn:") or ":sns:" not in topic:
        raise ValueError("PULSE_SNS_TOPIC_ARN must be an SNS topic ARN")
    boto3.client("sns").publish(
        TopicArn=topic,
        Subject="PulseLens alert",
        Message=f"PulseLens created alert for job {job}.\n\n{summary}",
    )
    return True
