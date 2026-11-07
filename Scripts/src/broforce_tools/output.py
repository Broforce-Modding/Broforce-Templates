"""JSON output: under --json a command's prints go to stderr and one JSON document goes to stdout."""
import json
import re
import sys
import traceback
from typing import Any, Callable, NoReturn, Optional

from .colors import init_colors

JSON_FLAG = '--json'

_ANSI = re.compile(r'\x1b\[[0-9;]*m')

_active = False
_document_stream: Optional[Any] = None
_document_written = False


def json_requested(args: list[str]) -> bool:
    """Whether --json is among args, before any '--' that ends the options."""
    for arg in args:
        if arg == '--':
            return False
        if arg == JSON_FLAG:
            return True
    return False


def json_mode() -> bool:
    return _active


def emit(document: Any) -> None:
    """Write the command's JSON document to the original stdout."""
    global _document_written
    _write(_document_stream or sys.stdout, document)
    _document_written = True


def _write(stream, document: Any) -> None:
    stream.write(json.dumps(document, indent=2) + '\n')
    stream.flush()


class _ErrorLines:
    def __init__(self):
        self.last: Optional[str] = None

    def see(self, line: str) -> None:
        line = _ANSI.sub('', line).strip()
        if line.startswith('Error:'):
            self.last = line[len('Error:'):].strip()


class _Tee:
    """A text stream writing through to target, passing each completed line to an _ErrorLines.

    It reports no terminal, so Colors stays off under --json whatever target is.
    """

    def __init__(self, target, errors: _ErrorLines):
        self._target = target
        self._errors = errors
        self._partial = ''

    @property
    def encoding(self):
        return getattr(self._target, 'encoding', 'utf-8')

    @property
    def errors(self):
        return getattr(self._target, 'errors', 'strict')

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    def fileno(self) -> int:
        return self._target.fileno()

    def write(self, text: str) -> int:
        self._target.write(text)
        lines = (self._partial + text).split('\n')
        self._partial = lines.pop()
        for line in lines:
            self._errors.see(line)
        return len(text)

    def flush(self) -> None:
        self._target.flush()

    def finish(self) -> None:
        if self._partial:
            self._errors.see(self._partial)
            self._partial = ''
        self.flush()


def _is_click_error(exc: BaseException) -> bool:
    # typer 0.26+ runs a private copy of Click whose ClickException it doesn't export, so match the class's shape
    return (callable(getattr(exc, 'show', None)) and callable(getattr(exc, 'format_message', None))
            and isinstance(getattr(exc, 'exit_code', None), int))


def _describe(exc: BaseException, detail: Any = None) -> str:
    message = str(exc) if detail is None else str(detail)
    return f"{type(exc).__name__}: {message}" if message else type(exc).__name__


def run_json(invoke: Callable[[], Any]) -> NoReturn:
    """Run invoke, a Click entry in non-standalone mode, as a --json command, and exit with its code.

    stdout and stderr both go to stderr while it runs. A failure that wrote no document gets
    {"error": ...}: the last Error: line, else the exception, or a usage error's message.
    """
    global _active, _document_stream, _document_written
    real_stdout, real_stderr = sys.stdout, sys.stderr
    error_lines = _ErrorLines()
    tees = (_Tee(real_stderr, error_lines), _Tee(real_stderr, error_lines))
    _active, _document_stream, _document_written = True, real_stdout, False
    sys.stdout, sys.stderr = tees
    init_colors()
    # error is the document's text when no Error: line was printed; fixed is the text whatever was printed
    code, error, fixed = 0, None, None
    try:
        result = invoke()
        # Non-standalone Click returns an Exit's code in place of raising it
        if isinstance(result, int) and not isinstance(result, bool) and result:
            code, error = result, f"Exit: {result}"
    except SystemExit as e:
        if e.code is None or isinstance(e.code, int):
            code = e.code or 0
        else:
            print(e.code, file=sys.stderr)
            code = 1
        error = _describe(e, e.code)
    except Exception as e:
        if _is_click_error(e):
            e.show()
            code, fixed = e.exit_code, e.format_message()
        else:
            traceback.print_exc()
            code, fixed = 1, _describe(e)
    finally:
        for tee in tees:
            tee.finish()
        sys.stdout, sys.stderr = real_stdout, real_stderr
        written = _document_written
        _active, _document_stream, _document_written = False, None, False
        init_colors()
    if code and not written:
        _write(real_stdout, {"error": fixed or error_lines.last or error})
    sys.exit(code)
