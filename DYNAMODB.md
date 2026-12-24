# Optional DynamoDB persistence for PulseLens

Use this for a small, single-worker demo. Without PULSE_DYNAMO_TABLE, bash start.sh uses the existing SQLite file. With the variable exported, the app requires AWS access and uses an in-memory SQLite working copy. The old SQLite file is untouched. The UI stage named SQLite database still runs SQL locally.

## Local verification

Use Python 3.12 in a virtual environment. No AWS resources are needed.

    python3.12 -m venv .venv
    .venv/bin/python -m pip install -r requirements-aws.txt 'moto[dynamodb]==5.2.7'
    .venv/bin/python verify_dynamo.py

## EC2 configuration

Create one dedicated DynamoDB table, for example PulseLens, with a String partition key named pk, no sort key, no secondary indexes and on-demand billing. AWS charges may apply. Give the EC2 instance role dynamodb:GetItem, dynamodb:PutItem and dynamodb:BatchWriteItem on only that table. Use an empty table for a new installation. Export these variables in the shell or service environment, adjusting the region and name to match your table.

    export AWS_DEFAULT_REGION=ap-south-1
    export PULSE_DYNAMO_TABLE=PulseLens

For a fresh installation run bash start.sh. Keep the app private on localhost. Run one process per table. Do not run multiple EC2 instances against the same table.

## Optional existing data transfer

Stop all writers and back up the source database. Install requirements-aws.txt in the virtual environment first. With the variables above exported and before starting the app, run the following from the project directory, adjusting the source path.

    .venv/bin/python import_sqlite.py pulse.sqlite3

The importer expects the current schema, opens the source read-only and refuses to overwrite an initialized destination. Starting the app can resume imported schedules and pending jobs. Check counts and recent reports before resuming use. Unsetting PULSE_DYNAMO_TABLE returns to the local database. Changes in AWS are not copied back.

## Design and limits

The head item holds a revision and a manifest. Each changed SQL table is serialized into compressed JSON blocks keyed by table/version/chunk. Blocks are written before a conditional head update. Startup uses strongly consistent key reads. Reports, filtering and job polling use local SQL indexes. There are no per-review DynamoDB indexes or direct DynamoDB analytics queries.

A failed write or stale revision stops database access until restart. Check the last operation after restarting. Interrupted writes or failed cleanup can leave unreferenced blocks. Keep the table private and account for sensitive imported data in backups and orphaned blocks.

Every change rewrites the affected logical tables, including jobs during progress updates. Large histories and uploads can increase memory, latency and AWS costs substantially. This design is unsuitable for high traffic or large datasets. Use a dedicated test table to measure before deployment.

## Optional SNS email alerts

SNS is optional. When PULSE_SNS_TOPIC_ARN is unset, alerts stay in the dashboard. To email alert recipients, create a Standard SNS topic named PulseLensAlerts in ap-south-1, subscribe email endpoints, and have each recipient confirm the subscription. Set PULSE_SNS_TOPIC_ARN to that topic's ARN. Add sns:Publish on that exact topic ARN to the EC2 role policy. New high/critical or drift alerts are sent once per alert job. Delivery failures are logged while the dashboard alert remains available. SNS email subscriptions require confirmation and AWS charges may apply.
