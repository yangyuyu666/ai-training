import json

import httpx
import pytest

from app.config import Settings
from app.llm import LLMGateway, output_json_schema


@pytest.mark.parametrize('thinking', [False, True, None])
def test_thinking_parameter_is_sent_or_omitted(thinking):
    requests = []

    def handle(request):
        requests.append(json.loads(request.content))
        output = {'characters': [], 'annotations': [], 'summary': '测试'}
        return httpx.Response(200, json={'choices': [
            {'finish_reason': 'stop', 'message': {'content': json.dumps(output)}}
        ]})

    settings = Settings(_env_file=None, llm_api_key='test-only', llm_enable_thinking=thinking)
    gateway = LLMGateway(settings, transport=httpx.MockTransport(handle))
    gateway.analyze({'units': []}, lambda _: None)
    if thinking is None:
        assert 'enable_thinking' not in requests[0]
    else:
        assert requests[0]['enable_thinking'] is thinking


def test_empty_thinking_configuration_omits_provider_specific_parameter():
    assert Settings(_env_file=None, llm_enable_thinking='').llm_enable_thinking is None


def test_schema_requires_the_full_envelope_and_nested_annotation_fields():
    schema = output_json_schema()
    assert set(schema['required']) == {'characters', 'annotations', 'summary'}
    assert schema['additionalProperties'] is False
    for name in ('ModelCharacter', 'ModelAnnotation'):
        definition = schema['$defs'][name]
        assert set(definition['required']) == set(definition['properties'])
        assert definition['additionalProperties'] is False


@pytest.mark.parametrize('mode', ['json_schema', 'json_object'])
def test_gateway_uses_configured_output_constraint(mode):
    bodies = []

    def handle(request):
        bodies.append(json.loads(request.content))
        output = {'characters': [], 'annotations': [], 'summary': '测试'}
        return httpx.Response(200, json={'choices': [
            {'finish_reason': 'stop', 'message': {'content': json.dumps(output)}}
        ]})

    settings = Settings(_env_file=None, llm_api_key='test-only', llm_response_format=mode)
    LLMGateway(settings, transport=httpx.MockTransport(handle)).analyze({}, lambda _: None)
    assert bodies[0]['response_format']['type'] == mode
    if mode == 'json_schema':
        assert bodies[0]['response_format']['json_schema']['strict'] is True
