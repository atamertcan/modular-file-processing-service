import json
import struct
from config import MAX_MESSAGE_SIZE

#I could have used struct.pack("L", socket.htonl(length)) but it won't works as 4 byte since L is 8 bytes at Linux/Mac. So I solved with !I
HEADER = struct.Struct("!I")

#bad data like too large, bad JSON, not an object
class FramingError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message

#connection closed before complete message arrived
class ConnectionClosed(Exception):
    def __init__(self, received=0):
        super().__init__(f"connection closed after {received} bytes")
        self.received = received

#convert the dict to JSON bytes, put the 4-byte length in front and send everything
def send_message(channel, obj):
    buffer = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    if len(buffer) > MAX_MESSAGE_SIZE:
        raise FramingError("MESSAGE_TOO_LARGE", "Control message exceeds 64kb")
    size = HEADER.pack(len(buffer))
    channel.sendall(size + buffer)

#to get desired size bytes but main usage is for getting header and body separately
def recv_exact(channel, size):
    buf = b""
    while len(buf) < size:
        chunk = channel.recv(size - len(buf))
        if not chunk:
            raise ConnectionClosed(len(buf))
        buf += chunk
    return buf

#getting messages with this func and then parse json to dict
def recv_message(channel):
    size_data = recv_exact(channel, HEADER.size)
    size = HEADER.unpack(size_data)[0]
    if size > MAX_MESSAGE_SIZE:
        raise FramingError("MESSAGE_TOO_LARGE",
                           f"Declared message length {size} exceeds the 64kb limit")
    if size == 0:
        raise FramingError("INVALID_MESSAGE", "Empty control message")
    buf = recv_exact(channel, size)
    try:
        obj = json.loads(buf.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise FramingError("INVALID_JSON", "Control message is not valid UTF-8 JSON")
    if not isinstance(obj, dict):
        raise FramingError("INVALID_MESSAGE", "Control message must be a JSON object")
    return obj
