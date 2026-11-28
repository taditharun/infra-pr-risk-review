from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Lock
import unittest
from unittest.mock import Mock, patch

from src.ai.config import Settings
from src.ai.dynamo import DynamoState
from src.ai.service import create_service


class AtomicDynamo:
    """Offline transaction simulator: checks every condition before any mutation."""
    def __init__(self):
        self.lock, self.rows, self.tokens = Lock(), {}, set()

    def transact_write_items(self, TransactItems, ClientRequestToken):
        with self.lock:
            if ClientRequestToken in self.tokens:
                return {}
            updates = []
            for item in TransactItems:
                update = item['Update']
                key = update['Key']['pk']['S']
                values = {k: int(v['N']) for k, v in update['ExpressionAttributeValues'].items()}
                row = self.rows.get(key, {'requests': 0, 'tokens': 0, 'micro_usd': 0})
                if row['requests'] >= values[':limit']:
                    raise RuntimeError('conditional request limit')
                if ':tokens' in values and (row['tokens'] > values[':remaining_tokens']
                                           or row['micro_usd'] > values[':remaining_cost']):
                    raise RuntimeError('conditional budget limit')
                updates.append((key, {'requests': row['requests'] + 1,
                                     'tokens': row['tokens'] + values.get(':tokens', 0),
                                     'micro_usd': row['micro_usd'] + values.get(':cost', 0)}))
            self.rows.update(updates)
            self.tokens.add(ClientRequestToken)


class TestDynamo(unittest.TestCase):
    def setUp(self):
        self.cfg = Settings(daily_requests=5, monthly_requests=50)
        self.client = AtomicDynamo()
        self.now = 1795867200

    def state(self, cfg=None):
        return DynamoState(self.client, 'infraguard-usage', cfg or self.cfg, clock=lambda: self.now)

    def test_concurrent_workers_share_atomic_global_daily_limit(self):
        workers = [self.state() for _ in range(40)]
        with ThreadPoolExecutor(max_workers=16) as pool:
            results = list(pool.map(lambda pair: pair[1].reserve(100, 64, 'tenant-' + str(pair[0])), enumerate(workers)))
        self.assertEqual(sum(results), 5)
        month = next(row for key, row in self.client.rows.items() if ':month:' in key)
        self.assertEqual(month['requests'], 5)
        self.assertEqual(month['tokens'], 5 * 164)
        self.assertEqual(month['micro_usd'], 5 * 840)

    def test_token_and_cost_limits_rollback_every_bucket(self):
        for cfg in (replace(self.cfg, monthly_tokens=164), replace(self.cfg, monthly_micro_usd=840)):
            self.client = AtomicDynamo()
            state = self.state(cfg)
            self.assertTrue(state.reserve(100, 64, 'one'))
            snapshot = dict(self.client.rows)
            self.assertFalse(state.reserve(100, 64, 'two'))
            self.assertEqual(snapshot, self.client.rows)

    def test_concurrent_monthly_request_token_and_cost_limits(self):
        for limits in ({'monthly_requests': 3}, {'monthly_tokens': 492}, {'monthly_micro_usd': 2520}):
            with self.subTest(limits=limits):
                self.client = AtomicDynamo()
                cfg = replace(self.cfg, daily_requests=100, **limits)
                with ThreadPoolExecutor(max_workers=12) as pool:
                    results = list(pool.map(lambda index: self.state(cfg).reserve(100, 64, 't-' + str(index)), range(40)))
                self.assertEqual(sum(results), 3)
                month = next(row for key, row in self.client.rows.items() if ':month:' in key)
                self.assertEqual(month, {'requests': 3, 'tokens': 492, 'micro_usd': 2520})

    def test_monthly_limit_persists_across_daily_rollover(self):
        state = self.state(replace(self.cfg, monthly_requests=1))
        self.assertTrue(state.reserve(100, 64, 'one'))
        self.now += 86400
        self.assertFalse(state.reserve(100, 64, 'one'))

    def test_zero_limits_invalid_bounds_and_outage_deny(self):
        self.assertFalse(self.state(replace(self.cfg, daily_requests=0)).reserve(1, 1, 'one'))
        for args in ((-1, 0, 'one'), (8193, 0, 'one'), (True, 0, 'one'), (0, 0, '../tenant')):
            self.assertFalse(self.state().reserve(*args))
        failing = DynamoState(Mock(transact_write_items=Mock(side_effect=RuntimeError('secret'))),
                              'infraguard-usage', self.cfg)
        self.assertFalse(failing.reserve(100, 64, 'one'))

    def test_cache_expiry_and_storage_failure(self):
        client = Mock()
        state = DynamoState(client, 'infraguard-usage', self.cfg, clock=lambda: self.now)
        client.get_item.return_value = {'Item': {'expires': {'N': str(self.now - 1)}, 'value': {'S': '{"old":true}'}}}
        self.assertIsNone(state.get('key'))
        client.get_item.return_value['Item']['expires']['N'] = str(self.now + 1)
        self.assertEqual(state.get('key'), {'old': True})
        state.put('key', {'response': {'items': []}, 'chunks': []})
        self.assertNotIn('plan', str(client.put_item.call_args))
        client.get_item.side_effect = RuntimeError('secret')
        self.assertIsNone(state.get('key'))
        client.put_item.side_effect = RuntimeError('secret')
        state.put('key', {})

    def test_real_sdk_request_shape_and_idempotency_token_offline(self):
        import boto3
        from botocore.stub import Stubber, ANY
        client = boto3.client('dynamodb', region_name='us-east-1', aws_access_key_id='SYNTHETIC',
                              aws_secret_access_key='SYNTHETIC')
        with Stubber(client) as stub:
            stub.add_response('transact_write_items', {}, {'TransactItems': ANY, 'ClientRequestToken': ANY})
            self.assertTrue(DynamoState(client, 'infraguard-usage', self.cfg).reserve(100, 64, 'one'))
            stub.assert_no_pending_responses()
        mock = Mock()
        DynamoState(mock, 'infraguard-usage', self.cfg).reserve(100, 64, 'one')
        args = mock.transact_write_items.call_args.kwargs
        self.assertEqual(len(args['TransactItems']), 3)
        self.assertEqual(len(args['ClientRequestToken']), 36)
        for update in args['TransactItems']:
            self.assertIn('ConditionExpression', update['Update'])

    def test_hosted_gate_cannot_be_bypassed_by_local_or_unverified_state(self):
        fake = Mock(distributed=True)
        for state in (None, fake, self.state()):
            with patch.dict('os.environ', {'INFRAGUARD_ENV': 'hosted'}, clear=True):
                service = create_service(replace(self.cfg, enabled=True), state=state)
                self.assertEqual(service.unavailable_reason, 'distributed_quota_required')
