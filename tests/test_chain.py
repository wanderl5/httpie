import json
import pytest
import threading
import time
from http.server import HTTPServer, BaseHTTPRequestHandler

from httpie.cli.chain import (
    ExtractionRule,
    extract_from_response,
    parse_chain_args,
    build_chain_args,
    ChainRequest,
    _simple_jsonpath,
    _parse_jsonpath,
    ChainExecutionError,
    format_error_report,
)
from unittest.mock import MagicMock


class TestJsonPath:
    def test_parse_simple_path(self):
        segments = _parse_jsonpath('$.token')
        assert segments == ['token']

    def test_parse_nested_path(self):
        segments = _parse_jsonpath('$.user.id')
        assert segments == ['user', 'id']

    def test_parse_array_index(self):
        segments = _parse_jsonpath('$.items[0].id')
        assert segments == ['items', 0, 'id']

    def test_parse_root_array(self):
        segments = _parse_jsonpath('$[0].name')
        assert segments == [0, 'name']

    def test_parse_quoted_key_brackets(self):
        segments = _parse_jsonpath("$.['user name'].id")
        assert segments == ['user name', 'id']

    def test_parse_double_quoted_key_brackets(self):
        segments = _parse_jsonpath('$."user name".id')
        assert segments == ['user name', 'id']

    def test_parse_double_quoted_key_direct(self):
        segments = _parse_jsonpath('$."user name".id')
        assert segments == ['user name', 'id']

    def test_simple_jsonpath_object(self):
        data = {'token': 'abc123', 'user': {'id': 456}}
        assert _simple_jsonpath(data, '$.token') == 'abc123'
        assert _simple_jsonpath(data, '$.user.id') == 456

    def test_simple_jsonpath_array(self):
        data = {'items': [{'id': 1}, {'id': 2}, {'id': 3}]}
        assert _simple_jsonpath(data, '$.items[0].id') == 1
        assert _simple_jsonpath(data, '$.items[1].id') == 2

    def test_simple_jsonpath_root_array(self):
        data = [{'name': 'a'}, {'name': 'b'}]
        assert _simple_jsonpath(data, '$[0].name') == 'a'
        assert _simple_jsonpath(data, '$[1].name') == 'b'

    def test_simple_jsonpath_quoted_key(self):
        data = {'user name': {'id': 123}}
        assert _simple_jsonpath(data, '$."user name".id') == 123
        assert _simple_jsonpath(data, "$.['user name'].id") == 123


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

    def test_parse_with_variable_name_prefix(self):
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

    def test_extract_from_array(self):
        response = MagicMock()
        response.json.return_value = {'items': [{'id': 1}, {'id': 2}]}
        result = extract_from_response(response, 'json:$.items[0].id')
        assert result == 1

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
        requests, remaining = parse_chain_args(args)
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
        requests, remaining = parse_chain_args(args)
        assert len(requests) == 2
        assert requests[0].method == 'POST'
        assert requests[1].method == 'GET'
        assert len(requests[0].extract_rules) == 1

    def test_parse_request_with_headers(self):
        args = ['GET', 'http://example.com/api', 'Accept:application/json', 'X-Custom:value']
        requests, remaining = parse_chain_args(args)
        assert len(requests) == 1
        assert requests[0].headers == {'Accept': 'application/json', 'X-Custom': 'value'}

    def test_parse_chain_flag(self):
        args = ['--chain', 'GET', 'http://example.com']
        requests, remaining = parse_chain_args(args)
        assert len(requests) == 1

    def test_parse_url_params(self):
        args = ['GET', 'http://example.com/api', 'limit==10', 'page==2']
        requests, remaining = parse_chain_args(args)
        assert len(requests) == 1
        assert requests[0].params == {'limit': '10', 'page': '2'}

    def test_parse_extract_flag(self):
        args = ['POST', 'http://example.com/login', 'username=admin', '--extract', 'json:$.token->token', 'GET', 'http://example.com/api']
        requests, remaining = parse_chain_args(args)
        assert len(requests) == 2
        assert len(requests[0].extract_rules) == 1
        assert requests[0].extract_rules[0].source == 'json:$.token'
        assert requests[0].extract_rules[0].target == 'token'

    def test_parse_extract_equals(self):
        args = ['POST', 'http://example.com/login', '--extract=json:$.token->token', 'GET', 'http://example.com/api']
        requests, remaining = parse_chain_args(args)
        assert len(requests) == 2
        assert len(requests[0].extract_rules) == 1

    def test_parse_json_data_with_colon_equals(self):
        args = ['POST', 'http://example.com/data', 'active:=true', 'count:=42']
        requests, remaining = parse_chain_args(args)
        assert len(requests) == 1
        assert requests[0].data == {'active': True, 'count': 42}

    def test_parse_json_data_with_colon_equals_list(self):
        args = ['POST', 'http://example.com/data', 'items:=[1,2,3]']
        requests, remaining = parse_chain_args(args)
        assert len(requests) == 1
        assert requests[0].data == {'items': [1, 2, 3]}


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
        args = build_chain_args(request, {'id': '123', 'token': 'abc-123'})
        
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
        args = build_chain_args(request, {'user_id': '456'})
        
        assert args.data['user_id'] == '456'
        assert args.data['name'] == 'test'

    def test_build_args_with_params_variables(self):
        request = ChainRequest(
            method='GET',
            url='http://example.com/search',
            headers={},
            data=None,
            params={'q': '{query}', 'limit': '10'},
            extract_rules=[]
        )
        args = build_chain_args(request, {'query': 'python'})
        
        assert args.params['q'] == 'python'
        assert args.params['limit'] == '10'

    def test_build_args_has_max_headers(self):
        request = ChainRequest('GET', 'http://example.com', {}, {}, {}, [])
        args = build_chain_args(request, {})
        
        assert hasattr(args, 'max_headers')
        assert args.max_headers == 0


class TestChainExecutionError:
    def test_error_creation(self):
        error = ChainExecutionError(
            step=1,
            method='POST',
            url='http://example.com/login',
            message='Authentication failed',
            request_data={'headers': {'Content-Type': 'application/json'}},
            response_data={'status': 401, 'body': {'error': 'Unauthorized'}}
        )
        
        assert error.step == 1
        assert error.method == 'POST'
        assert error.url == 'http://example.com/login'
        assert str(error) == 'Authentication failed'

    def test_format_error_report(self):
        error = ChainExecutionError(
            step=2,
            method='GET',
            url='http://example.com/api/data',
            message='HTTP 401 Unauthorized',
            request_data={
                'headers': {'Authorization': 'Bearer invalid-token'},
                'data': None,
                'params': {'id': '123'}
            },
            response_data={
                'status': 401,
                'headers': {'Content-Type': 'application/json'},
                'body': {'error': 'Invalid token'}
            }
        )
        
        report = format_error_report(error)
        assert 'CHAIN FAILED AT STEP 2' in report
        assert 'GET http://example.com/api/data' in report
        assert 'HTTP 401 Unauthorized' in report
        assert 'Authorization:' in report
        assert 'Bearer invalid-token' in report
        assert '401' in report
        assert 'Invalid token' in report


class MockHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass
    
    def do_GET(self):
        if self.path == '/protected':
            auth_header = self.headers.get('Authorization', '')
            if auth_header == 'Bearer test-token-123':
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({'user': 'admin', 'data': 'secret'}).encode())
            else:
                self.send_response(401)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({'error': 'Unauthorized'}).encode())
        elif self.path == '/public':
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({'message': 'public data'}).encode())
        elif self.path.startswith('/search'):
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({'results': ['item1', 'item2']}).encode())
        else:
            self.send_response(404)
            self.end_headers()
    
    def do_POST(self):
        if self.path == '/login':
            content_length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(content_length).decode()
            try:
                data = json.loads(body)
                if data.get('username') == 'admin' and data.get('password') == 'secret':
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('X-User-ID', '456')
                    self.end_headers()
                    self.wfile.write(json.dumps({'token': 'test-token-123'}).encode())
                else:
                    self.send_response(401)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(json.dumps({'error': 'Invalid credentials'}).encode())
            except:
                self.send_response(400)
                self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()


class TestEndToEnd:
    @classmethod
    def setup_class(cls):
        cls.server = HTTPServer(('127.0.0.1', 8765), MockHandler)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever)
        cls.server_thread.daemon = True
        cls.server_thread.start()
        time.sleep(0.5)
    
    @classmethod
    def teardown_class(cls):
        cls.server.shutdown()
    
    def test_full_chain_flow(self):
        args_list = [
            '--chain',
            'POST', 'http://127.0.0.1:8765/login', 
            'username=admin', 'password=secret',
            'extract:json:$.token->token',
            'extract:header:X-User-ID->user_id',
            'GET', 'http://127.0.0.1:8765/protected',
            'Authorization:Bearer {token}',
            'fields==id,name'
        ]

        chain_requests, remaining = parse_chain_args(args_list)
        assert len(chain_requests) == 2
        
        request1 = chain_requests[0]
        assert request1.method == 'POST'
        assert request1.url == 'http://127.0.0.1:8765/login'
        assert request1.data == {'username': 'admin', 'password': 'secret'}
        assert len(request1.extract_rules) == 2
        
        request2 = chain_requests[1]
        assert request2.method == 'GET'
        assert request2.url == 'http://127.0.0.1:8765/protected'
        assert request2.headers == {'Authorization': 'Bearer {token}'}
        assert request2.params == {'fields': 'id,name'}
        
        variables = {'token': 'my-token', 'user_id': '456'}
        final_args = build_chain_args(request2, variables)
        assert final_args.url == 'http://127.0.0.1:8765/protected'
        assert final_args.headers['Authorization'] == 'Bearer my-token'
        assert final_args.params['fields'] == 'id,name'

    def test_chain_execution_success(self):
        from httpie.core import run_chain_mode, program
        from httpie.context import Environment
        from httpie.status import ExitStatus
        
        args = [
            '--chain',
            'POST', 'http://127.0.0.1:8765/login',
            'username=admin', 'password=secret',
            '--extract', 'json:$.token->token',
            'GET', 'http://127.0.0.1:8765/protected',
            'Authorization:Bearer {token}'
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

    def test_chain_execution_http_error(self):
        from httpie.core import run_chain_mode, program
        from httpie.context import Environment
        from httpie.status import ExitStatus
        
        args = [
            '--chain',
            'POST', 'http://127.0.0.1:8765/login',
            'username=wrong', 'password=wrong',
            '--extract', 'json:$.token->token',
            'GET', 'http://127.0.0.1:8765/protected',
            'Authorization:Bearer {token}'
        ]
        
        env = Environment()
        exit_status = run_chain_mode(
            args,
            env,
            program,
            lambda e, annotation=None: None,
            False
        )
        
        assert exit_status == ExitStatus.ERROR

    def test_chain_execution_extract_failure(self):
        from httpie.core import run_chain_mode, program
        from httpie.context import Environment
        from httpie.status import ExitStatus
        
        args = [
            '--chain',
            'GET', 'http://127.0.0.1:8765/public',
            '--extract', 'json:$.nonexistent->missing',
            'GET', 'http://127.0.0.1:8765/protected',
            'Authorization:Bearer {missing}'
        ]
        
        env = Environment()
        exit_status = run_chain_mode(
            args,
            env,
            program,
            lambda e, annotation=None: None,
            False
        )
        
        assert exit_status == ExitStatus.ERROR