"""Shared admission and evidence-only cache. All errors fail closed.

The table uses one string partition key `pk` and TTL attribute `expires`.
TTL is garbage collection; UTC bucket keys and application timestamps enforce expiry.
No Terraform input, key, model prose, or caller IP is stored here.
"""

from datetime import datetime, timedelta, timezone
import json
import re
from time import time
from uuid import uuid4


class DynamoState:
    distributed = True

    def __init__(self, client, table, settings, *, hosted_verified=False, clock=time):
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{3,255}", table):
            raise ValueError("Invalid quota table configuration.")
        self.client, self.table, self.settings = client, table, settings
        self.hosted_verified, self.clock = hosted_verified is True, clock

    def reserve(self, input_tokens, output_tokens, tenant):
        cfg = self.settings
        if (type(input_tokens) is not int or type(output_tokens) is not int
                or not 0 <= input_tokens <= cfg.max_input_tokens
                or not 0 <= output_tokens <= cfg.max_output_tokens
                or not isinstance(tenant, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", tenant)):
            return False
        tokens = input_tokens + output_tokens
        cost = input_tokens * 2 + output_tokens * 10  # conservative micro-USD reservation
        if tokens > cfg.monthly_tokens or cost > cfg.monthly_micro_usd:
            return False
        now = datetime.fromtimestamp(self.clock(), timezone.utc)
        day, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
        expiry = int((now + timedelta(days=62)).timestamp())
        buckets = [("day:" + day, cfg.daily_requests),
                   ("month:" + month, cfg.monthly_requests),
                   ("tenant:" + tenant + ":" + day, cfg.daily_requests)]
        writes = []
        for key, limit in buckets:
            if limit < 1:
                return False
            values = {":one": {"N": "1"}, ":limit": {"N": str(limit)},
                      ":expires": {"N": str(expiry)}}
            names = {"#r": "requests", "#e": "expires"}
            condition = "(attribute_not_exists(#r) OR #r < :limit)"
            update = "SET #e = :expires ADD #r :one"
            if key.startswith("month:"):
                names.update({"#t": "tokens", "#c": "micro_usd"})
                values.update({":tokens": {"N": str(tokens)}, ":cost": {"N": str(cost)},
                               ":remaining_tokens": {"N": str(cfg.monthly_tokens - tokens)},
                               ":remaining_cost": {"N": str(cfg.monthly_micro_usd - cost)}})
                condition += " AND (attribute_not_exists(#t) OR #t <= :remaining_tokens)"
                condition += " AND (attribute_not_exists(#c) OR #c <= :remaining_cost)"
                update += ", #t :tokens, #c :cost"
            writes.append({"Update": {"TableName": self.table, "Key": {"pk": {"S": "quota:v1:" + key}},
                                     "UpdateExpression": update, "ConditionExpression": condition,
                                     "ExpressionAttributeNames": names, "ExpressionAttributeValues": values}})
        try:
            # One atomic transaction across all three buckets; never read-then-write.
            # SDK transport retries reuse this idempotency token. A new provider
            # attempt gets a new token and reservation, including failed attempts.
            self.client.transact_write_items(TransactItems=writes, ClientRequestToken=str(uuid4()))
            return True
        except Exception:
            return False

    def get(self, key):
        try:
            row = self.client.get_item(TableName=self.table, Key={"pk": {"S": "cache:v1:" + key}},
                                       ConsistentRead=True).get("Item", {})
            if int(row["expires"]["N"]) <= self.clock():
                return None
            raw = row["value"]["S"]
            return json.loads(raw) if len(raw.encode()) <= 100000 else None
        except Exception:
            return None

    def put(self, key, value):
        raw = json.dumps(value, sort_keys=True)
        if len(raw.encode()) > 100000:
            return
        try:
            self.client.put_item(TableName=self.table, Item={"pk": {"S": "cache:v1:" + key},
                "expires": {"N": str(int(self.clock()) + self.settings.cache_seconds)}, "value": {"S": raw}})
        except Exception:
            pass  # a cache outage cannot change an approved deterministic report
