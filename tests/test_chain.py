import json
import pytest

from httpie.cli.chain import (
    ExtractionRule,
    extract_from_response,
    parse_chain_args,
    build_chain_args,
    ChainRequest,
)
from unittest.mock import MagicMock


class TestExtractionRule:
    def test_parse_json_extraction(self):
        rule = ExtractionRule.parse('json:$.token->token')
        assert rule.source == 'json:$.token'
        assert rule.target == 'token'
        assert rule.variable_name is None

    def test_parse_header_extraction(self):
        rule = ExtractionRule.parse('header:X-Token->token')
        assert rule.source == 'header:X-Token'
        assert rule.target == 'token'

    def test_parse_with_variable_name(self):
        rule = ExtractionRule.parse('$token->json:$.token')
        assert rule.source == 'json:$.token'
        assert rule.target == 'token'
        assert rule.variable_name == 'token'

    def test_invalid_rule_format(self):
        with pytest.raises(ValueError):
            ExtractionRule.parse('invalid_rule')


class TestExtractFromResponse:
    def test_extract_from_header(self):
        response = MagicMock()
        response.headers = {'X-Token': 'test-token-123'}
        result = extract_from_response(response, 'header:X-Token')
        assert result == 'test-token-123'

    def test_extract_from_json(self):
        response = MagicMock()
        response.json.return_value = {'token': 'json-token-456', 'user': {'name': 'test'}}
        result = extract_from_response(response, 'json:$.token')
        assert result == 'json-token-456'

    def test_extract_nested_json(self):
        response = MagicMock()
        response.json.return_value = {'data': {'user': {'id': 123}}}
        result = extract_from_response(response, 'json:$.data.user.id')
        assert result == 123

    def test_extract_status(self):
        response = MagicMock()
        response.status_code = 200
        result = extract_from_response(response, 'status')
        assert result == 200

    def test_extract_body(self):
        response = MagicMock()
        response.text = '{"key": "value"}'
        result = extract_from_response(response, 'body')
        assert result == '{"key": "value"}'

    def test_extract_unknown_source(self):
        response = MagicMock()
        with pytest.raises(ValueError):
            extract_from_response(response, 'unknown:test')


class TestParseChainArgs:
    def test_parse_single_request(self):
        args = ['POST', 'http://example.com/login', 'username=admin', 'password=secret']
        requests = parse_chain_args(args)
        assert len(requests) == 1
        assert requests[0].method == 'POST'
        assert requests[0].url == 'http://example.com/login'
        assert requests[0].data == {'username': 'admin', 'password': 'secret'}

    def test_parse_multiple_requests(self):
        args = [
            'POST', 'http://example.com/login', 'username=admin', 'password=secret',
            'extract:json:$.token->token',
            'GET', 'http://example.com/api/data', 'Authorization:Bearer:{token}'
        ]
        requests = parse_chain_args(args)
        assert len(requests) == 2
        assert requests[0].method == 'POST'
        assert requests[1].method == 'GET'
        assert len(requests[0].extract_rules) == 1

    def test_parse_request_with_headers(self):
        args = ['GET', 'http://example.com/api', 'Accept:application/json', 'X-Custom:value']
        requests = parse_chain_args(args)
        assert len(requests) == 1
        assert requests[0].headers == {'Accept': 'application/json', 'X-Custom': 'value'}

    def test_parse_chain_flag(self):
        args = ['--chain', 'GET', 'http://example.com']
        requests = parse_chain_args(args)
        assert len(requests) == 1


class TestBuildChainArgs:
    def test_build_args_with_variables(self):
        request = ChainRequest(
            method='GET',
            url='http://example.com/api/{id}',
            headers={'Authorization': 'Bearer {token}'},
            data=None,
            params={},
            extract_rules=[]
        )
        variables = {'id': '123', 'token': 'abc-123'}
        args = build_chain_args(request, variables)
        
        assert args.url == 'http://example.com/api/123'
        assert args.headers['Authorization'] == 'Bearer abc-123'
        assert args.method == 'GET'

    def test_build_args_with_data_variables(self):
        request = ChainRequest(
            method='POST',
            url='http://example.com/data',
            headers={},
            data={'user_id': '{user_id}', 'name': 'test'},
            params={},
            extract_rules=[]
        )
        variables = {'user_id': '456'}
        args = build_chain_args(request, variables)
        
        assert args.data['user_id'] == '456'
        assert args.data['name'] == 'test'


class TestChainIntegration:
    def test_chain_execution_flow(self, http_server):
        import argparse
        from httpie.core import run_chain_mode, program
        from httpie.context import Environment
        from httpie.status import ExitStatus
        
        args = [
            '--chain',
            'GET', f'{http_server}/headers',
            'extract:header:Content-Type->content_type',
            'GET', f'{http_server}/headers'
        ]
        
        env = Environment()
        exit_status = run_chain_mode(
            args, 
            env, 
            program,
            lambda e, annotation=None: None,
            False
        )
        
        assert exit_status == ExitStatus.SUCCESS