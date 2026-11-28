import os
import re

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
JOB_ID_RE = re.compile(r"^[0-9a-f]{32}$")

#return None when name is a valid basename otherwise error message
def check_filename(name):
    if not isinstance(name, str):
        return "filename must be a string"
    try:
        size = len(name.encode("utf-8"))
    except UnicodeEncodeError:
        return "filename must be valid UTF-8"
    if not 1 <= size <= 255:
        return "filename must contain 1-255 UTF-8 bytes"
    if name in (".", ".."):
        return "filename must not be . or .."
    if "/" in name or "\\" in name:
        return "filename must be a basename without path separators"
    return None

#case insensitive extension check
def has_extension(name, extension):
    return os.path.splitext(name)[1].lower() == extension.lower()

def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)
