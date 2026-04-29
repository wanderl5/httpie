import argparse
import json
import re
from typing import Any, Dict, List, Optional, Tuple, Union

import requests


def _parse_jsonpath(path: str) -> List[Union[str, int]]:
    """Parse JSONPath expression into a list of path segments."""
    segments = []
    
    if not path or path == '$':
        return segments
    
    remaining = path
    
    if remaining.startswith('$.'):
        remaining = remaining[2:]
    elif remaining.startswith('$['):
        remaining = remaining[1:]
    elif remaining.startswith('$'):
        remaining = remaining[1:]
    
    i = 0
    while i < len(remaining):
        if remaining[i] == '.':
            i += 1
            continue
        
        if remaining[i] == '[':
            end_bracket = remaining.find(']', i)
            if end_bracket == -1:
                raise ValueError(f"Invalid JSONPath: unclosed bracket in {path}")
            
            bracket_content = remaining[i+1:end_bracket]
            
            if bracket_content.startswith("'") and bracket_content.endswith("'"):
                segments.append(bracket_content[1:-1])
            elif bracket_content.startswith('"') and bracket_content.endswith('"'):
                segments.append(bracket_content[1:-1])
            else:
                try:
                    segments.append(int(bracket_content))
                except ValueError:
                    segments.append(bracket_content)
            
            i = end_bracket + 1
            continue
        
        if remaining[i] == '"':
            end_quote = remaining.find('"', i + 1)
            if end_quote == -1:
                raise ValueError(f"Invalid JSONPath: unclosed quote in {path}")
            segments.append(remaining[i+1:end_quote])
            i = end_quote + 1
            continue
        
        if remaining[i] == "'":
            end_quote = remaining.find("'", i + 1)
            if end_quote == -1:
                raise ValueError(f"Invalid JSONPath: unclosed quote in {path}")
            segments.append(remaining[i+1:end_quote])
            i = end_quote + 1
            continue
        
        dot_pos = remaining.find('.', i)
        bracket_pos = remaining.find('[', i)
        quote_pos = min(
            remaining.find('"', i), 
            remaining.find("'", i)
        )
        
        min_pos = None
        for pos in [dot_pos, bracket_pos, quote_pos]:
            if pos != -1:
                if min_pos is None or pos < min_pos:
                    min_pos = pos
        
        if min_pos is None:
            segments.append(remaining[i:])
            break
        
        segments.append(remaining[i:min_pos])
        i = min_pos
    
    return segments


def _simple_jsonpath(data: Any, path: str) -> Any:
    """Evaluate a JSONPath expression against data."""
    if not path:
        return data
    
    try:
        segments = _parse_jsonpath(path)
    except ValueError:
        return None
    
    current = data
    
    for segment in segments:
        if current is None:
            return None
        
        if isinstance(segment, int):
            if isinstance(current, list) and 0 <= segment < len(current):
                current = current[segment]
            else:
                return None
        else:
            if isinstance(current, dict) and segment in current:
                current = current[segment]
            elif isinstance(current, dict):
                keys = [k for k in current if re.match(segment, k)]
                if len(keys) == 1:
                    current = current[keys[0]]
                else:
                    return None
            else:
                return None
    
    return current


class ExtractionRule:
    def __init__(self, source: str, target: str, variable_name: str):
        self.source = source
        self.target = target
        self.variable_name = variable_name

    @classmethod
    def parse(cls, rule_str: str) -> 'ExtractionRule':
        parts = rule_str.split('->')
        if len(parts) != 2:
            raise ValueError(f"Invalid extraction rule: {rule_str}. Expected format: source->target")
        
        source_part = parts[0].strip()
        target_part = parts[1].strip()
        
        var_name_match = re.match(r'\$(\w+)', source_part)
        if var_name_match:
            variable_name = var_name_match.group(1)
            if len(source_part) == len(variable_name) + 1:
                source = target_part
                target = variable_name
            else:
                source = source_part[len(variable_name) + 1:]
                target = target_part
        else:
            variable_name = None
            source = source_part
            target = target_part
        
        return cls(source, target, variable_name)


def extract_from_response(response: requests.Response, source: str) -> Any:
    if source.startswith('header:'):
        header_name = source[7:]
        return response.headers.get(header_name)
    elif source.startswith('json:'):
        jsonpath_expr = source[5:]
        try:
            data = response.json()
            return _simple_jsonpath(data, jsonpath_expr)
        except (json.JSONDecodeError, Exception):
            return None
    elif source == 'status':
        return response.status_code
    elif source == 'body':
        return response.text
    else:
        raise ValueError(f"Unknown extraction source: {source}")


class ChainRequest:
    def __init__(self, method: str, url: str, headers: Dict[str, str], 
                 data: Dict[str, Any], params: Dict[str, str], extract_rules: List[ExtractionRule]):
        self.method = method
        self.url = url
        self.headers = headers
        self.data = data
        self.params = params
        self.extract_rules = extract_rules


def parse_chain_args(args_list: List[str]) -> Tuple[List[ChainRequest], List[str]]:
    requests = []
    current_request = None
    extract_rules = []
    remaining_args = []
    
    i = 0
    while i < len(args_list):
        arg = args_list[i]
        
        if arg == '--chain':
            i += 1
            continue
        
        if arg.startswith('--extract='):
            rule_str = arg[10:]
            extract_rules.append(ExtractionRule.parse(rule_str))
            i += 1
            continue
        
        if arg == '--extract':
            if i + 1 < len(args_list):
                rule_str = args_list[i + 1]
                extract_rules.append(ExtractionRule.parse(rule_str))
                i += 2
                continue
            else:
                remaining_args.append(arg)
                i += 1
                continue
        
        if arg.startswith('extract:'):
            rule_str = arg[8:]
            extract_rules.append(ExtractionRule.parse(rule_str))
            i += 1
            continue
        
        method_pattern = re.match(r'^([A-Z]+)$', arg)
        if method_pattern:
            method = method_pattern.group(1)
            if current_request:
                current_request.extract_rules = extract_rules[:]
                requests.append(current_request)
                extract_rules = []
            
            url = args_list[i + 1] if i + 1 < len(args_list) else ''
            current_request = ChainRequest(method, url, {}, {}, {}, [])
            i += 2
            continue
        
        if current_request:
            if arg.startswith('--'):
                remaining_args.append(arg)
                i += 1
                continue
            
            if ':' in arg and '=' not in arg and not arg.startswith('@'):
                parts = arg.split(':', 1)
                current_request.headers[parts[0]] = parts[1]
            elif arg.count('=') >= 2 and '==' in arg:
                idx = arg.find('==')
                key = arg[:idx]
                value = arg[idx + 2:]
                current_request.params[key] = value
            elif ':=' in arg:
                idx = arg.find(':=')
                key = arg[:idx]
                value_str = arg[idx + 2:]
                if not current_request.data:
                    current_request.data = {}
                try:
                    current_request.data[key] = json.loads(value_str)
                except json.JSONDecodeError:
                    current_request.data[key] = value_str
            elif '=' in arg:
                parts = arg.split('=', 1)
                key, value = parts[0], parts[1]
                if not current_request.data:
                    current_request.data = {}
                if value.startswith('@'):
                    current_request.data[key] = value
                elif value.startswith(':'):
                    try:
                        current_request.data[key] = json.loads(value[1:])
                    except json.JSONDecodeError:
                        current_request.data[key] = value[1:]
                else:
                    current_request.data[key] = value
            elif '@' in arg:
                if not current_request.data:
                    current_request.data = {}
                parts = arg.split('@', 1)
                current_request.data[parts[0]] = arg
            i += 1
            continue
        
        remaining_args.append(arg)
        i += 1
    
    if current_request:
        current_request.extract_rules = extract_rules[:]
        requests.append(current_request)
    
    return requests, remaining_args


def build_chain_args(request: ChainRequest, variables: Dict[str, Any]) -> argparse.Namespace:
    url = request.url
    headers = dict(request.headers)
    data = dict(request.data) if request.data else None
    params = dict(request.params)
    
    for var_name, value in variables.items():
        str_value = str(value)
        url = url.replace(f'${{{var_name}}}', str_value)
        url = url.replace(f'${var_name}', str_value)
        url = url.replace(f'{{{var_name}}}', str_value)
        
        for key in list(headers.keys()):
            if isinstance(headers[key], str):
                headers[key] = headers[key].replace(f'${{{var_name}}}', str_value)
                headers[key] = headers[key].replace(f'${var_name}', str_value)
                headers[key] = headers[key].replace(f'{{{var_name}}}', str_value)
        
        if data:
            for key in list(data.keys()):
                if isinstance(data[key], str):
                    data[key] = data[key].replace(f'${{{var_name}}}', str_value)
                    data[key] = data[key].replace(f'${var_name}', str_value)
                    data[key] = data[key].replace(f'{{{var_name}}}', str_value)
        
        for key in list(params.keys()):
            if isinstance(params[key], str):
                params[key] = params[key].replace(f'${{{var_name}}}', str_value)
                params[key] = params[key].replace(f'${var_name}', str_value)
                params[key] = params[key].replace(f'{{{var_name}}}', str_value)
    
    args = argparse.Namespace()
    args.method = request.method
    args.url = url
    args.headers = headers
    args.data = data
    args.params = params
    args.json = data is not None
    args.form = False
    args.multipart = False
    args.files = {}
    args.auth = None
    args.auth_plugin = None
    args.proxy = []
    args.timeout = 0
    args.verify = 'yes'
    args.compress = 0
    args.chunked = False
    args.redirects = False
    args.max_redirects = 30
    args.max_headers = 0
    args.offline = False
    args.stream = False
    args.quiet = 0
    args.verbose = 0
    args.all = False
    args.output_file = None
    args.output_file_specified = False
    args.download = False
    args.download_resume = False
    args.check_status = True
    args.path_as_is = False
    args.prettify = 'all'
    args.style = 'default'
    args.format_options = []
    args.output_options = 'hb'
    args.output_options_history = None
    args.session = None
    args.session_read_only = None
    args.cert = None
    args.cert_key = None
    args.cert_key_pass = None
    args.ssl_version = None
    args.ciphers = None
    args.ignore_netrc = False
    args.ignore_stdin = False
    args.default_scheme = 'http'
    args.debug = False
    args.traceback = False
    args.raw = None
    args.boundary = None
    args.request_type = 'json' if data else None
    args.multipart_data = {}
    args.response_charset = None
    args.response_mime = None
    args.follow = False
    
    return args


class ChainExecutionError(Exception):
    def __init__(self, step: int, method: str, url: str, message: str, 
                 request_data: dict = None, response_data: dict = None):
        super().__init__(message)
        self.step = step
        self.method = method
        self.url = url
        self.request_data = request_data
        self.response_data = response_data


def format_error_report(error: ChainExecutionError) -> str:
    report = [
        f"\n{'='*60}",
        f"CHAIN FAILED AT STEP {error.step}",
        f"{'='*60}",
        f"Request: {error.method} {error.url}",
        f"Error: {error.args[0]}",
    ]
    
    if error.request_data:
        report.append("\n--- Request Details ---")
        if 'headers' in error.request_data:
            report.append("Headers:")
            for k, v in error.request_data['headers'].items():
                report.append(f"  {k}: {v}")
        if 'data' in error.request_data and error.request_data['data']:
            report.append("Body:")
            report.append(json.dumps(error.request_data['data'], indent=2))
        if 'params' in error.request_data and error.request_data['params']:
            report.append("URL Params:")
            for k, v in error.request_data['params'].items():
                report.append(f"  {k}: {v}")
    
    if error.response_data:
        report.append("\n--- Response Details ---")
        if 'status' in error.response_data:
            report.append(f"Status: {error.response_data['status']}")
        if 'headers' in error.response_data:
            report.append("Headers:")
            for k, v in error.response_data['headers'].items():
                report.append(f"  {k}: {v}")
        if 'body' in error.response_data:
            report.append("Body:")
            body = error.response_data['body']
            if isinstance(body, dict):
                report.append(json.dumps(body, indent=2))
            else:
                report.append(str(body)[:2000])
    
    report.append(f"\n{'='*60}")
    return '\n'.join(report)