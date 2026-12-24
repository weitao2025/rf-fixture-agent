from __future__ import annotations

import sys


# Ordered by trustworthiness.  UTF-8 must be tried before the CJK legacy
# codecs because ``gb18030`` accepts almost any byte sequence and would
# otherwise silently mangle valid UTF-8 Chinese output.
_UTF8_BOM = b"\xef\xbb\xbf"
_STRICT_CANDIDATES = ("utf-8", "gb18030", "cp1252")
_UTF8_REPLACEMENT_LIMIT = 0.01


def _utf16_payload(payload: bytes) -> str | None:
    for encoding in ("utf-16", "utf-16-le", "utf-16-be"):
        try:
            return payload.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def decode_cli_bytes(payload: bytes | bytearray | None) -> tuple[str, str]:
    """Decode raw child-process output without assuming one encoding.

    ``lceda-pro`` is a Windows GUI binary, so its console output can be UTF-8,
    the active ANSI code page (GBK on Chinese Windows) or UTF-16 depending on
    how it was launched and which build is installed.  Decoding with a fixed
    ``utf-8`` codec is what produced replacement characters in the GUI log
    panel; this helper probes the real bytes instead.

    Returns ``(text, encoding_used)``.  The encoding name is surfaced in CLI
    error details so a wrong guess is diagnosable from the report alone.
    """

    raw = bytes(payload or b"")
    if not raw:
        return "", "empty"
    if raw.startswith(_UTF8_BOM):
        try:
            return raw.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError:
            pass
    if raw[:2] in {b"\xff\xfe", b"\xfe\xff"} or (b"\x00" in raw and len(raw) > 2):
        decoded = _utf16_payload(raw)
        if decoded is not None:
            return decoded, "utf-16"
    for encoding in _STRICT_CANDIDATES:
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    # Mixed or truncated console output: UTF-8 with replacement is still far
    # better than falling through to a single-byte codec that hides corruption.
    fallback = raw.decode("utf-8", "replace")
    bad_ratio = fallback.count("\ufffd") / max(len(fallback), 1)
    if bad_ratio <= _UTF8_REPLACEMENT_LIMIT:
        return fallback, "utf-8/replace"
    return raw.decode("latin-1"), "latin-1"


def configure_standard_streams() -> None:
    """Force UTF-8 on the CLI text streams before anything is printed.

    On Chinese Windows a piped or redirected stdout uses the ANSI code page
    (cp936/GBK).  ``print(json.dumps(..., ensure_ascii=False))`` then writes
    GBK bytes, and every UTF-8 reader -- CI logs, PowerShell pipes, report
    tooling -- sees mojibake even though the text itself is correct.

    ``TextIOWrapper.reconfigure`` swaps the codec on the existing stream, so
    shell redirection keeps working.  Streams without ``reconfigure`` (pytest
    capture, ``io.StringIO``) are left untouched.
    """

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            continue
