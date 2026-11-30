import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from src.ai.config import Settings
from src.ai.service import ExplanationService
from src.api.app import ApiSettings, create_app, service_from_environment
from src.api.scenarios import scenario
from src.read_plan import format_change, parse_plan


class TestApi(unittest.TestCase):
    def setUp(self):
        self.service = ExplanationService(Settings())
        self.client = TestClient(create_app(explanations=self.service))
        self.addCleanup(self.client.close)

    def test_health_is_honest_and_ai_disabled(self):
        value = self.client.get('/api/health').json()
        self.assertEqual(value['status'], 'ok')
        self.assertFalse(value['ai']['available'])
        self.assertFalse(value['ai']['live_provider_checked'])
        self.assertEqual(value['observability'], {'connected': False, 'source': None, 'metrics': None})

    def test_catalog_and_all_scenarios_analyze_without_registration(self):
        items = self.client.get('/api/scenarios').json()['scenarios']
        self.assertEqual(len(items), 5)
        for item in items:
            with self.subTest(scenario=item['id']):
                value = self.client.get('/api/scenarios/' + item['id']).json()
                response = self.client.post('/api/analyze', json={'plan': value['plan']})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['report']['decision']['source'], 'deterministic')

    def test_deletion_and_both_replacement_orders_preserve_review_warning(self):
        for name in ('delete-plan', 'replace-delete-create-plan', 'replace-create-delete-plan'):
            plan = json.loads((Path(__file__).parents[1] / 'fixtures' / (name + '.json')).read_text())
            response = self.client.post('/api/analyze', json={'plan': plan})
            self.assertEqual(response.status_code, 200)
            report = response.json()['report']
            self.assertTrue(report['decision']['failed'])
            self.assertEqual(report['resources'][0]['actions'], plan['resource_changes'][0]['change']['actions'])
            self.assertIn('[Review required]', format_change(parse_plan(plan)[0]))

    def test_reports_strip_values_and_remain_schema_compatible(self):
        plan = scenario('database-replacement')['plan']
        plan['resource_changes'][0]['change']['after']['password'] = 'SYNTHETIC_SECRET_123'
        plan['variables'] = {'token': {'value': 'SYNTHETIC_SECRET_123'}}
        response = self.client.post('/api/analyze', json={'plan': plan})
        self.assertNotIn('SYNTHETIC_SECRET_123', response.text)
        value = response.json()
        self.assertIn('reviewer_action', value['report']['findings'][0])
        self.assertIn('# InfraGuard AI', value['markdown'])
        self.assertFalse(value['policy']['conftest_executed'])
        import jsonschema
        schema = json.loads((Path(__file__).parents[1] / 'schemas/report-v1.json').read_text())
        jsonschema.validate(value['report'], schema)

    def test_threshold_is_explicit_and_deterministic(self):
        plan = scenario('public-ssh')['plan']
        for threshold, failed in [('high', True), ('critical', False), ('none', False)]:
            result = self.client.post('/api/analyze', json={'plan': plan, 'threshold': threshold}).json()
            self.assertEqual(result['report']['decision']['failed'], failed)

    def test_invalid_json_duplicate_fields_nonfinite_and_missing_fields_are_safe(self):
        for raw in ('{', '{}', '{"plan":{},"plan":{}}', '{"plan":{"resource_changes":[],"resource_changes":[]}}', '{"plan":{"x":NaN}}',
                    '{"plan":"SYNTHETIC_SECRET_123"}', '{"plan":{},"unknown":"SYNTHETIC_SECRET_123"}'):
            response = self.client.post('/api/analyze', content=raw, headers={'Content-Type': 'application/json'})
            self.assertEqual(response.status_code, 422)
            self.assertNotIn('SYNTHETIC_SECRET_123', response.text)

    def test_invalid_plans_unknown_values_and_resource_limit(self):
        cases = [({}, 422), ({'resource_changes': [{}] * 501}, 422), ({'planned_values': {}}, 200)]
        plan = json.loads((Path(__file__).parents[1] / 'fixtures/unknown-sensitive-plan.json').read_text())
        cases.append((plan, 200))
        for value, status in cases:
            self.assertEqual(self.client.post('/api/analyze', json={'plan': value}).status_code, status)

    def test_http_boundary_rejects_ambiguous_duplicate_addresses(self):
        plan = scenario('public-ssh')['plan']
        plan['resource_changes'] *= 2
        self.assertEqual(self.client.post('/api/analyze', json={'plan': plan}).status_code, 422)

    def test_byte_limit_applies_with_content_length_and_chunked_body(self):
        with TestClient(create_app(settings=ApiSettings(max_body_bytes=1024), explanations=self.service)) as client:
            headers = {'Content-Type': 'application/json'}
            self.assertEqual(client.post('/api/analyze', content='x' * 1025, headers=headers).status_code, 413)
            self.assertEqual(client.post('/api/analyze', content=iter([b'x' * 600, b'x' * 600]), headers=headers).status_code, 413)

    def test_media_types_and_cors(self):
        self.assertEqual(self.client.post('/api/analyze', content='{}').status_code, 415)
        self.assertEqual(self.client.post('/api/analyze', json={}, headers={'Content-Encoding': 'gzip'}).status_code, 415)
        response = self.client.options('/api/analyze', headers={'Origin': 'http://localhost:5173',
                                                            'Access-Control-Request-Method': 'POST'})
        self.assertEqual(response.headers['access-control-allow-origin'], 'http://localhost:5173')
        self.assertNotIn('access-control-allow-credentials', response.headers)
        response = self.client.post('/api/analyze', json={}, headers={'Origin': 'https://untrusted.example'})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn('access-control-allow-origin', response.headers)
        with self.assertRaises(ValueError):
            ApiSettings(origins=('*',))
        with patch.dict('os.environ', {'INFRAGUARD_CORS_ORIGINS': '*'}):
            with self.assertRaises(ValueError):
                ApiSettings.from_env()

    def test_configured_site_origin_is_exact(self):
        settings = ApiSettings(origins=('https://taditharun.github.io',))
        with TestClient(create_app(settings=settings, explanations=self.service)) as client:
            response = client.options('/api/analyze', headers={
                'Origin': 'https://taditharun.github.io',
                'Access-Control-Request-Method': 'POST',
            })
            self.assertEqual(response.headers['access-control-allow-origin'], 'https://taditharun.github.io')
            response = client.options('/api/analyze', headers={
                'Origin': 'https://evil.example',
                'Access-Control-Request-Method': 'POST',
            })
            self.assertNotIn('access-control-allow-origin', response.headers)

    def test_burst_limit_returns_retry_after(self):
        with TestClient(create_app(settings=ApiSettings(requests_per_minute=1), explanations=self.service)) as client:
            self.assertEqual(client.get('/api/scenarios').status_code, 200)
            response = client.get('/api/scenarios')
            self.assertEqual(response.status_code, 429)
            self.assertEqual(response.headers['retry-after'], '60')
            self.assertEqual(client.get('/api/health').status_code, 200)

    def test_explanations_restrict_input_to_approved_scenarios_and_server_tenant(self):
        self.service.explain = Mock(wraps=self.service.explain)
        response = self.client.post('/api/explanations', json={'scenario_id': 'public-ssh'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['advisory']['status'], 'saved')
        self.assertEqual(response.json()['advisory']['source'], 'saved_sample')
        self.assertTrue(response.json()['advisory']['evidence_trace']['evidence_missing'])
        self.assertEqual(response.json()['advisory']['evidence_trace']['model_inference'], 'none')
        self.service.explain.assert_called_once_with(['IG009'], tenant='anonymous-scenarios')
        for value in ({'scenario_id': 'public-ssh', 'plan': {}}, {'rule_ids': ['IG001']},
                      {'scenario_id': 'public-ssh', 'tenant': 'bypass'}):
            self.assertEqual(self.client.post('/api/explanations', json=value).status_code, 422)
        self.assertEqual(self.client.post('/api/explanations', json={'scenario_id': 'unknown'}).status_code, 404)
        self.assertEqual(self.client.get('/api/scenarios/unknown').status_code, 404)
        self.assertEqual(self.service.explain.call_count, 1)

    def test_saved_sample_only_matches_its_approved_scenario(self):
        response = self.client.post('/api/explanations', json={'scenario_id': 'public-ssh'})
        advisory = response.json()['advisory']
        self.assertEqual(advisory['source'], 'saved_sample')
        self.assertEqual(advisory['items'][0]['rule_id'], 'IG009')
        self.assertIsNone(advisory['items'][0]['explanations'][0]['citation'])
        other = self.client.post('/api/explanations', json={'scenario_id': 'wildcard-iam'})
        self.assertEqual(other.json()['advisory']['source'], 'bundled_rules')

    def test_provider_outage_has_deterministic_fallback(self):
        self.service.explain = Mock(side_effect=RuntimeError('SYNTHETIC_SECRET_123'))
        response = self.client.post('/api/explanations', json={'scenario_id': 'public-ssh'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['advisory']['reason'], 'enrichment_unavailable')
        self.assertEqual(response.json()['advisory']['source'], 'saved_sample')
        self.assertNotIn('SYNTHETIC_SECRET_123', response.text)
        result = self.client.post('/api/analyze', json={'plan': scenario('public-ssh')['plan']}).json()
        self.assertTrue(result['report']['decision']['failed'])

    def test_hosted_ai_requires_verification_without_constructing_aws_or_gemini(self):
        for environment in ({'AWS_LAMBDA_FUNCTION_NAME': 'test'}, {'INFRAGUARD_ENV': 'hosted'}):
            with patch.dict('os.environ', {'INFRAGUARD_AI_ENABLED': 'true', **environment}, clear=True), \
                    patch('boto3.client', side_effect=AssertionError('No AWS allowed')), \
                    patch('google.genai.Client', side_effect=AssertionError('No Gemini allowed')):
                self.assertEqual(service_from_environment().unavailable_reason, 'distributed_quota_required')

    def test_verified_hosted_configuration_wires_the_distributed_adapter(self):
        from src.ai.dynamo import DynamoState
        environment = {'INFRAGUARD_ENV': 'hosted', 'INFRAGUARD_AI_ENABLED': 'true',
                       'INFRAGUARD_DISTRIBUTED_QUOTAS_VERIFIED': 'true',
                       'INFRAGUARD_QUOTA_TABLE': 'synthetic-usage'}
        with patch.dict('os.environ', environment, clear=True), patch('boto3.client') as client, \
                patch('src.api.app.create_service') as factory:
            service_from_environment()
            state = factory.call_args.kwargs['state']
            self.assertIsInstance(state, DynamoState)
            self.assertTrue(state.hosted_verified)
            self.assertIs(state.client, client.return_value)
            client.assert_called_once()

    def test_logs_contain_counts_only(self):
        plan = scenario('public-ssh')['plan']
        with self.assertLogs('infraguard.api', level='INFO') as logs:
            self.client.post('/api/analyze', json={'plan': plan})
        self.assertNotIn('aws_vpc', str(logs.output))
        self.assertIn('analysis_completed', str(logs.output))

    def test_lambda_http_api_adapter_without_external_calls(self):
        from mangum import Mangum
        handler = Mangum(create_app(explanations=self.service), lifespan='off')
        event = {'version': '2.0', 'routeKey': 'GET /api/health', 'rawPath': '/api/health',
                 'rawQueryString': '', 'headers': {'host': 'example.test'},
                 'requestContext': {'http': {'method': 'GET', 'path': '/api/health',
                                           'sourceIp': '127.0.0.1', 'protocol': 'HTTP/1.1'}},
                 'isBase64Encoded': False}
        result = handler(event, Mock())
        self.assertEqual(result['statusCode'], 200)
        self.assertEqual(json.loads(result['body'])['engine'], 'deterministic')
