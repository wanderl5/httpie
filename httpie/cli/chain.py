import argparse
import json
import re
from typing import Any, Dict, List, Optional, Tuple, Union

import requests


def _simple_jsonpath(data: Any, path: str) -> Any:
    if not path.startswith('$'):
        path = '$.' + path
    
    parts = path.split('.')
    current = data
    
    for part in parts:
        if part == '$':
            continue
        
        if part.startswith('[') and part.endswith(']'):
            index = int(part[1:-1])
            if isinstance(current, list) and 0 <= index < len(current):
                current = current[index]
            else:
                return None
        elif isinstance(current, dict) and part in current:
            current = current[part]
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
            source = source_part[len(variable_name) + 1:]
        else:
            variable_name = None
            source = source_part
        
        return cls(source, target_part, variable_name)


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


def inject_into_request(args: argparse.Namespace, variable_name: str, value: Any):
    if args.url:
        args.url = args.url.replace(f'${{{variable_name}}}', str(value))
    
    if args.headers:
        for key in list(args.headers.keys()):
            if args.headers[key] is not None and isinstance(args.headers[key], str):
                args.headers[key] = args.headers[key].replace(f'${{{variable_name}}}', str(value))
    
    if isinstance(args.data, dict):
        for key in args.data:
            if isinstance(args.data[key], str):
                args.data[key] = args.data[key].replace(f'${{{variable_name}}}', str(value))
    
    if args.params:
        for key in list(args.params.keys()):
            if isinstance(args.params[key], str):
                args.params[key] = args.params[key].replace(f'${{{variable_name}}}', str(value))


class ChainRequest:
    def __init__(self, method: str, url: str, headers: Dict[str, str], 
                 data: Any, params: Dict[str, str], extract_rules: List[ExtractionRule]):
        self.method = method
        self.url = url
        self.headers = headers
        self.data = data
        self.params = params
        self.extract_rules = extract_rules


def parse_chain_args(args_list: List[str]) -> List[ChainRequest]:
    requests = []
    current_request = None
    extract_rules = []
    
    i = 0
    while i < len(args_list):
        arg = args_list[i]
        
        if arg == '--chain':
            i += 1
            continue
        
        if arg.startswith('extract:'):
            rule_str = arg[8:]
            extract_rules.append(ExtractionRule.parse(rule_str))
            i += 1
            continue
        
        if arg.startswith(('GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS', 'HEAD')):
            if current_request:
                current_request.extract_rules = extract_rules
                requests.append(current_request)
                extract_rules = []
            
            method = arg
            url = args_list[i + 1] if i + 1 < len(args_list) else ''
            current_request = ChainRequest(method, url, {}, None, {}, [])
            i += 2
            continue
        
        if current_request:
            if ':' in arg and '=' not in arg:
                parts = arg.split(':', 1)
                current_request.headers[parts[0]] = parts[1]
            elif '=' in arg:
                parts = arg.split('=', 1)
                key, value = parts[0], parts[1]
                if not current_request.data:
                    current_request.data = {}
                current_request.data[key] = value
            elif '@' in arg:
                if not current_request.data:
                    current_request.data = {}
                current_request.data[arg.split('@')[0]] = arg
            i += 1
            continue
        
        i += 1
    
    if current_request:
        current_request.extract_rules = extract_rules
        requests.append(current_request)
    
    return requests


def build_chain_args(request: ChainRequest, variables: Dict[str, Any]) -> argparse.Namespace:
    url = request.url
    headers = dict(request.headers)
    data = request.data
    
    for var_name, value in variables.items():
        url = url.replace(f'${{{var_name}}}', str(value))
        url = url.replace(f'${var_name}', str(value))
        url = url.replace(f'{{{var_name}}}', str(value))
        for key in headers:
            if isinstance(headers[key], str):
                headers[key] = headers[key].replace(f'${{{var_name}}}', str(value))
                headers[key] = headers[key].replace(f'${var_name}', str(value))
                headers[key] = headers[key].replace(f'{{{var_name}}}', str(value))
        if isinstance(data, dict):
            for key in data:
                if isinstance(data[key], str):
                    data[key] = data[key].replace(f'${{{var_name}}}', str(value))
                    data[key] = data[key].replace(f'${var_name}', str(value))
                    data[key] = data[key].replace(f'{{{var_name}}}', str(value))
    
    args = argparse.Namespace()
    args.method = request.method
    args.url = url
    args.headers = headers
    args.data = data
    args.params = request.params
    args.json = data is not None
    args.form = False
    args.multipart = False
    args.files = {}
    args.auth = None
    args.proxy = []
    args.timeout = 0
    args.verify = 'yes'
    args.compress = 0
    args.chunked = False
    args.redirects = False
    args.max_redirects = 30
    args.offline = False
    args.stream = False
    args.quiet = 0
    args.verbose = 0
    args.all = False
    args.output_file = None
    args.output_file_specified = False
    args.download = False
    args.download_resume = False
    args.check_status = False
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
    
    return args