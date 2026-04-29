import argparse
import json
import os
import platform
import sys
import socket
from typing import List, Optional, Union, Callable, Any

import requests
from pygments import __version__ as pygments_version
from requests import __version__ as requests_version

from . import __version__ as httpie_version
from .cli.constants import OUT_REQ_BODY
from .cli.nested_json import NestedJSONSyntaxError
from .client import collect_messages
from .context import Environment, LogLevel
from .downloads import Downloader
from .models import (
    RequestsMessageKind,
    OutputOptions
)
from .output.models import ProcessingOptions
from .output.writer import write_message, write_stream, write_raw_data, MESSAGE_SEPARATOR_BYTES
from .plugins.registry import plugin_manager
from .status import ExitStatus, http_status_to_exit_status
from .utils import unwrap_context
from .internal.update_warnings import check_updates
from .internal.daemon_runner import is_daemon_mode, run_daemon_task


class PathNotFound:
    """Sentinel class to distinguish between path not found and JSON null."""
    pass


def parse_jsonpath(path: str) -> list:
    """
    Parse a JSONPath expression into a list of steps.
    
    Supported syntax:
    - `.key` or `key` - property access
    - `['key']` or `["key"]` - property access (quoted)
    - `[index]` - array index (integer)
    - `[*]` - array wildcard (all elements)
    - `..key` - recursive descent (find key anywhere in subtree)
    
    Returns a list of tuples (step_type, value):
    - ('property', key)
    - ('index', index)
    - ('wildcard', None)
    - ('recursive', key)
    
    Returns None if the path is malformed.
    """
    steps = []
    i = 0
    path_len = len(path)
    
    if path.startswith('$'):
        i += 1
    
    while i < path_len:
        char = path[i]
        
        if char == '.':
            i += 1
            if i < path_len and path[i] == '.':
                if i + 1 >= path_len:
                    return None
                i += 1
                key = ''
                while i < path_len and path[i] not in '.[':
                    key += path[i]
                    i += 1
                if not key:
                    return None
                steps.append(('recursive', key))
            else:
                if i >= path_len:
                    return None
                key = ''
                while i < path_len and path[i] not in '.[]':
                    key += path[i]
                    i += 1
                if key:
                    steps.append(('property', key))
        
        elif char == '[':
            i += 1
            if i >= path_len:
                return None
            
            if path[i] == "'":
                i += 1
                key = ''
                while i < path_len and path[i] != "'":
                    key += path[i]
                    i += 1
                if i >= path_len:
                    return None
                i += 1
                if i >= path_len or path[i] != ']':
                    return None
                i += 1
                steps.append(('property', key))
            
            elif path[i] == '"':
                i += 1
                key = ''
                while i < path_len and path[i] != '"':
                    key += path[i]
                    i += 1
                if i >= path_len:
                    return None
                i += 1
                if i >= path_len or path[i] != ']':
                    return None
                i += 1
                steps.append(('property', key))
            
            elif path[i] == '*':
                i += 1
                if i >= path_len or path[i] != ']':
                    return None
                i += 1
                steps.append(('wildcard', None))
            
            else:
                if not path[i].isdigit() and path[i] != '-':
                    return None
                index_str = ''
                while i < path_len and path[i] != ']':
                    if not path[i].isdigit() and path[i] != '-':
                        return None
                    index_str += path[i]
                    i += 1
                if i >= path_len:
                    return None
                i += 1
                try:
                    index = int(index_str)
                    steps.append(('index', index))
                except ValueError:
                    return None
        
        elif char == ']':
            return None
        
        else:
            if char == ']':
                return None
            key = ''
            while i < path_len and path[i] not in '.[]':
                key += path[i]
                i += 1
            if key:
                steps.append(('property', key))
    
    return steps


def jsonpath_query(data: Any, steps: list, index: int = 0) -> list:
    """
    Recursively evaluate JSONPath steps against data.
    Returns a list of matching values.
    """
    if index >= len(steps):
        return [data]
    
    step_type, step_value = steps[index]
    results = []
    
    if step_type == 'property':
        if isinstance(data, dict) and step_value in data:
            results.extend(jsonpath_query(data[step_value], steps, index + 1))
    
    elif step_type == 'index':
        if isinstance(data, list) and 0 <= step_value < len(data):
            results.extend(jsonpath_query(data[step_value], steps, index + 1))
    
    elif step_type == 'wildcard':
        if isinstance(data, list):
            for item in data:
                results.extend(jsonpath_query(item, steps, index + 1))
    
    elif step_type == 'recursive':
        # Search recursively for key
        if isinstance(data, dict):
            if step_value in data:
                results.extend(jsonpath_query(data[step_value], steps, index + 1))
            for value in data.values():
                results.extend(jsonpath_query(value, steps, index))
        elif isinstance(data, list):
            for item in data:
                results.extend(jsonpath_query(item, steps, index))
    
    return results


def extract_json_field(data: dict, path: str) -> Any:
    """
    Extract fields from a JSON object using JSONPath.
    Returns PathNotFound sentinel if path doesn't match,
    otherwise returns the matching values (as a list).
    
    Supports:
    - data.profile.email - dot notation
    - data['profile']['email'] - bracket notation
    - data.items[0] - array index
    - data.items[*] - array wildcard (all elements)
    - data..email - recursive descent
    
    Example:
        data = {'data': {'profile': {'email': 'test@example.com'}}}
        extract_json_field(data, 'data.profile.email') -> ['test@example.com']
        extract_json_field(data, 'data.items[*].name') -> ['Item 1', 'Item 2']
    """
    steps = parse_jsonpath(path)
    if steps is None:
        return PathNotFound
    
    results = jsonpath_query(data, steps)
    if not results:
        return PathNotFound
    
    return results


def process_extract_fields(
    env: Environment,
    response: requests.Response,
    extract_fields: str
) -> bool:
    """
    Process the --extract/-e option: extract specific fields from JSON response.
    Returns True if extraction was successful, False otherwise.
    """
    try:
        response_body = response.text
        data = json.loads(response_body)
    except json.JSONDecodeError:
        env.stderr.write(f'error: response body is not valid JSON\n')
        return False
    
    paths = [p.strip() for p in extract_fields.split(',') if p.strip()]
    success = True
    
    for path in paths:
        result = extract_json_field(data, path)
        
        if result is PathNotFound:
            env.stderr.write(f'error: path "{path}" not found in response\n')
            success = False
            continue
        
        for item in result:
            if isinstance(item, (dict, list)):
                env.stdout.write(json.dumps(item) + '\n')
            elif item is None:
                env.stdout.write('null\n')
            elif isinstance(item, bool):
                env.stdout.write('true\n' if item else 'false\n')
            elif isinstance(item, (int, float)):
                env.stdout.write(str(item) + '\n')
            else:
                env.stdout.write(json.dumps(item) + '\n')
    
    env.stdout.flush()
    return success


# noinspection PyDefaultArgument
def raw_main(
    parser: argparse.ArgumentParser,
    main_program: Callable[[argparse.Namespace, Environment], ExitStatus],
    args: List[Union[str, bytes]] = sys.argv,
    env: Environment = Environment(),
    use_default_options: bool = True,
) -> ExitStatus:
    program_name, *args = args
    env.program_name = os.path.basename(program_name)
    args = decode_raw_args(args, env.stdin_encoding)

    if is_daemon_mode(args):
        return run_daemon_task(env, args)

    plugin_manager.load_installed_plugins(env.config.plugins_dir)

    if use_default_options and env.config.default_options:
        args = env.config.default_options + args

    include_debug_info = '--debug' in args
    include_traceback = include_debug_info or '--traceback' in args

    def handle_generic_error(e, annotation=None):
        msg = str(e)
        if hasattr(e, 'request'):
            request = e.request
            if hasattr(request, 'url'):
                msg = (
                    f'{msg} while doing a {request.method}'
                    f' request to URL: {request.url}'
                )
        if annotation:
            msg += annotation
        env.log_error(f'{type(e).__name__}: {msg}')
        if include_traceback:
            raise

    if include_debug_info:
        print_debug_info(env)
        if args == ['--debug']:
            return ExitStatus.SUCCESS

    exit_status = ExitStatus.SUCCESS

    try:
        parsed_args = parser.parse_args(
            args=args,
            env=env,
        )
    except NestedJSONSyntaxError as exc:
        env.stderr.write(str(exc) + "\n")
        if include_traceback:
            raise
        exit_status = ExitStatus.ERROR
    except KeyboardInterrupt:
        env.stderr.write('\n')
        if include_traceback:
            raise
        exit_status = ExitStatus.ERROR_CTRL_C
    except SystemExit as e:
        if e.code != ExitStatus.SUCCESS:
            env.stderr.write('\n')
            if include_traceback:
                raise
            exit_status = ExitStatus.ERROR
    else:
        check_updates(env)
        try:
            exit_status = main_program(
                args=parsed_args,
                env=env,
            )
        except KeyboardInterrupt:
            env.stderr.write('\n')
            if include_traceback:
                raise
            exit_status = ExitStatus.ERROR_CTRL_C
        except SystemExit as e:
            if e.code != ExitStatus.SUCCESS:
                env.stderr.write('\n')
                if include_traceback:
                    raise
                exit_status = ExitStatus.ERROR
        except requests.Timeout:
            exit_status = ExitStatus.ERROR_TIMEOUT
            env.log_error(f'Request timed out ({parsed_args.timeout}s).')
        except requests.TooManyRedirects:
            exit_status = ExitStatus.ERROR_TOO_MANY_REDIRECTS
            env.log_error(
                f'Too many redirects'
                f' (--max-redirects={parsed_args.max_redirects}).'
            )
        except requests.exceptions.ConnectionError as exc:
            annotation = None
            original_exc = unwrap_context(exc)
            if isinstance(original_exc, socket.gaierror):
                if original_exc.errno == socket.EAI_AGAIN:
                    annotation = '\nCouldn’t connect to a DNS server. Please check your connection and try again.'
                elif original_exc.errno == socket.EAI_NONAME:
                    annotation = '\nCouldn’t resolve the given hostname. Please check the URL and try again.'
                propagated_exc = original_exc
            else:
                propagated_exc = exc

            handle_generic_error(propagated_exc, annotation=annotation)
            exit_status = ExitStatus.ERROR
        except Exception as e:
            # TODO: Further distinction between expected and unexpected errors.
            handle_generic_error(e)
            exit_status = ExitStatus.ERROR

    return exit_status


def main(
    args: List[Union[str, bytes]] = sys.argv,
    env: Environment = Environment()
) -> ExitStatus:
    """
    The main function.

    Pre-process args, handle some special types of invocations,
    and run the main program with error handling.

    Return exit status code.

    """

    from .cli.definition import parser

    return raw_main(
        parser=parser,
        main_program=program,
        args=args,
        env=env
    )


def program(args: argparse.Namespace, env: Environment) -> ExitStatus:
    """
    The main program without error handling.

    """
    # TODO: Refactor and drastically simplify, especially so that the separator logic is elsewhere.
    exit_status = ExitStatus.SUCCESS
    downloader = None
    initial_request: Optional[requests.PreparedRequest] = None
    final_response: Optional[requests.Response] = None
    processing_options = ProcessingOptions.from_raw_args(args)

    def separate():
        getattr(env.stdout, 'buffer', env.stdout).write(MESSAGE_SEPARATOR_BYTES)

    def request_body_read_callback(chunk: bytes):
        should_pipe_to_stdout = bool(
            # Request body output desired
            OUT_REQ_BODY in args.output_options
            # & not `.read()` already pre-request (e.g., for  compression)
            and initial_request
            # & non-EOF chunk
            and chunk
        )
        if should_pipe_to_stdout:
            return write_raw_data(
                env,
                chunk,
                processing_options=processing_options,
                headers=initial_request.headers
            )

    try:
        if args.download:
            args.follow = True  # --download implies --follow.
            downloader = Downloader(env, output_file=args.output_file, resume=args.download_resume)
            downloader.pre_request(args.headers)
        messages = collect_messages(env, args=args,
                                    request_body_read_callback=request_body_read_callback)
        force_separator = False
        prev_with_body = False

        # Process messages as they’re generated
        for message in messages:
            output_options = OutputOptions.from_message(message, args.output_options)

            do_write_body = output_options.body
            if prev_with_body and output_options.any() and (force_separator or not env.stdout_isatty):
                # Separate after a previous message with body, if needed. See test_tokens.py.
                separate()
            force_separator = False
            if output_options.kind is RequestsMessageKind.REQUEST:
                if not initial_request:
                    initial_request = message
                if output_options.body:
                    is_streamed_upload = not isinstance(message.body, (str, bytes))
                    do_write_body = not is_streamed_upload
                    force_separator = is_streamed_upload and env.stdout_isatty
            else:
                final_response = message
                if args.check_status or downloader:
                    exit_status = http_status_to_exit_status(http_status=message.status_code, follow=args.follow)
                    if exit_status != ExitStatus.SUCCESS and (not env.stdout_isatty or args.quiet == 1):
                        env.log_error(f'HTTP {message.raw.status} {message.raw.reason}', level=LogLevel.WARNING)
            
            if args.extract_fields and output_options.kind is RequestsMessageKind.RESPONSE:
                if not process_extract_fields(env, message, args.extract_fields):
                    exit_status = ExitStatus.ERROR
            else:
                write_message(
                    requests_message=message,
                    env=env,
                    output_options=output_options._replace(
                        body=do_write_body
                    ),
                    processing_options=processing_options
                )
            prev_with_body = output_options.body

        # Cleanup
        if force_separator:
            separate()
        if downloader and exit_status == ExitStatus.SUCCESS:
            # Last response body download.
            download_stream, download_to = downloader.start(
                initial_url=initial_request.url,
                final_response=final_response,
            )
            write_stream(stream=download_stream, outfile=download_to, flush=False)
            downloader.finish()
            if downloader.interrupted:
                exit_status = ExitStatus.ERROR
                env.log_error(
                    f'Incomplete download: size={downloader.status.total_size};'
                    f' downloaded={downloader.status.downloaded}'
                )
        return exit_status

    finally:
        if downloader and not downloader.finished:
            downloader.failed()
        if args.output_file and args.output_file_specified:
            args.output_file.close()


def print_debug_info(env: Environment):
    env.stderr.writelines([
        f'HTTPie {httpie_version}\n',
        f'Requests {requests_version}\n',
        f'Pygments {pygments_version}\n',
        f'Python {sys.version}\n{sys.executable}\n',
        f'{platform.system()} {platform.release()}',
    ])
    env.stderr.write('\n\n')
    env.stderr.write(repr(env))
    env.stderr.write('\n\n')
    env.stderr.write(repr(plugin_manager))
    env.stderr.write('\n')


def decode_raw_args(
    args: List[Union[str, bytes]],
    stdin_encoding: str
) -> List[str]:
    """
    Convert all bytes args to str
    by decoding them using stdin encoding.

    """
    return [
        arg.decode(stdin_encoding)
        if type(arg) is bytes else arg
        for arg in args
    ]
