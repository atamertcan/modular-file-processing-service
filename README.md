# Modular File Processing Service

A client-server application that accepts a data-processing job, receives its input file, runs an approved
operation on a separate worker, and returns the result to the client. It combines REST for job control,
TCP for file transfer, JSON for network messages, and RPC for remote processing. The optional WebSocket
monitor is not implemented.

## 1. Installation

Requirements: Python 3 (tested with Python 3.13.7 on Windows 11).

| Package | Version | Used by |
|---|---|---|
| Flask | 3.1.3 | `api_server.py` (REST API) |
| requests | 2.34.2 | `client.py` (REST calls) |

Everything else (sockets, `socketserver`, `threading`, `json`, `hashlib`, `csv`, `decimal`, `logging`) is from
the Python standard library.

```powershell
python -m venv venv
venv\Scripts\activate
pip install flask requests
```

## 2. Starting the system

Start the components in this order, each in its own terminal (with the virtual environment activated):

```powershell
python rpc_worker.py
```

```powershell
python api_server.py
```

```powershell
python client.py --operation text_report --file samples/notes.txt
```

`api_server.py` starts both the REST API and the TCP file-transfer listener in the same process, so they share
the in-memory job registry. `rpc_worker.py` is a separate process.

### Addresses and ports

| Component | Default address | Started by |
|---|---|---|
| REST API | `127.0.0.1:5000` | `api_server.py` |
| TCP file transfer | `127.0.0.1:5001` | `api_server.py` (background thread) |
| RPC worker | `127.0.0.1:5002` | `rpc_worker.py` |

All settings are in `config.py` and can be changed with environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `BIND_HOST` | `127.0.0.1` | Address the servers listen on. Use `0.0.0.0` for clients on other computers. |
| `API_PORT`, `FILE_PORT`, `RPC_PORT` | `5000`, `5001`, `5002` | Ports |
| `WORKER_HOST` | `127.0.0.1` | Address the REST API uses to reach the RPC worker |
| `DATA_DIR` | `<project>/data` | Shared data directory for job files and logs |

Example for clients on another computer:

```powershell
$env:BIND_HOST = "0.0.0.0"; python rpc_worker.py
```

```powershell
$env:BIND_HOST = "0.0.0.0"; python api_server.py
```

```powershell
python client.py --host 192.168.1.20 --operation csv_summary --file samples/scores.csv
```

### Example commands

```powershell
python client.py --operation text_report --file samples/notes.txt
```

```powershell
python client.py --operation csv_summary --file samples/scores.csv
```

The client runs the whole workflow: it lists the operations, creates a job, uploads the file over TCP, starts
processing, polls the job status until it is no longer `PROCESSING`, prints the result, downloads the report over
TCP, verifies its SHA-256 and saves it as `<job_id>_<report_filename>` in the current directory.

Sample input files are in `samples/`.

## 3. Operations

| Operation | Accepted file | Result |
|---|---|---|
| `text_report` | UTF-8 `.txt` | `character_count` (Unicode characters after decoding), `word_count` (whitespace-separated tokens), `line_count` (`splitlines()`, an empty file has 0 lines) |
| `csv_summary` | UTF-8 `.csv` (optional BOM) | `data_row_count` (without the header) and `columns`, an array in header order |

`csv_summary` rules:
- The header must contain non-empty, unique column names after trimming whitespace.
- Quoted fields and escaped delimiters are parsed with the standard `csv` module.
- Completely blank records are ignored; a record such as `,,` is a data row.
- Every data row must have the same number of fields as the header, otherwise the job fails with `INVALID_CSV`.
- Whitespace-only cells are empty.
- A column with at least one non-empty value where all non-empty values are finite numbers reports
  `value_count`, `min`, `max`, `mean` (mean rounded to two decimals with `decimal` `ROUND_HALF_UP`).
  Every other column reports `non_empty_count`.
- A header-only CSV is valid: `data_row_count` is 0 and every column has `non_empty_count` 0.

```json
{"character_count": 11, "word_count": 2, "line_count": 1}
```

```json
{"data_row_count": 2, "columns": [{"name": "name", "non_empty_count": 2},
 {"name": "score", "value_count": 2, "min": 70.0, "max": 90.0, "mean": 80.0}]}
```

The result is returned by `GET /api/jobs/{job_id}/result` and also saved as a report file
(`text_report.json` or `csv_summary.json`) that can be downloaded over TCP.

## 4. REST API (port 5000)

Every request and response body is JSON. Every error response has a top-level object
`{"error": {"code": "...", "message": "..."}}` and never contains a Python traceback.

| Method and path | Responses |
|---|---|
| `GET /api/operations` | 200 `{"operations": [{name, extension, description}, ...]}` |
| `POST /api/jobs` | body `{"operation", "filename"}` -> 201 `{job_id, status: "WAITING_FOR_UPLOAD"}`; 400 `INVALID_REQUEST`, `UNKNOWN_OPERATION`, `INVALID_FILENAME` |
| `POST /api/jobs/{job_id}/run` | READY job -> 202 `{job_id, status: "PROCESSING"}`; unknown job 404 `JOB_NOT_FOUND`; any other status 409 `JOB_NOT_READY` with `job_id` and `status` |
| `GET /api/jobs/{job_id}` | 200 `{job_id, operation, filename, status, error}` (`error` is null unless FAILED); unknown job 404 |
| `GET /api/jobs/{job_id}/result` | COMPLETED 200 `{job_id, status, result, report_filename}`; PROCESSING 202 `{job_id, status}`; WAITING_FOR_UPLOAD or READY 409 `{error, job_id, status}`; FAILED 422 `{error, job_id, status}`; unknown job 404 |

Unknown URLs return 404 `NOT_FOUND`, wrong methods 405 `METHOD_NOT_ALLOWED`, and unexpected server errors
500 `INTERNAL_ERROR`, all in the same JSON error shape.

Filename rules (checked when the job is created): 1-255 UTF-8 bytes, not `.` or `..`, no `/` or `\`, and the
extension must match the operation (case-insensitive).

## 5. TCP framing and file transfer (port 5001)

### Framing

Every control message is a 4-byte unsigned big-endian length (`struct` format `!I`) followed by that many bytes
of UTF-8 JSON. The JSON must be an object. The maximum control message size is 64 KiB
(`MAX_MESSAGE_SIZE = 65536`). Because TCP is a byte stream, `recv_exact` loops until exactly the requested
number of bytes has arrived (`framing.py`).

### Upload

One upload or download per TCP connection.

```
client -> [framed] {"action":"UPLOAD","job_id":"<id>","filename":"notes.txt","size":11,"sha256":"<hex-digest>"}
client -> exactly size raw bytes
server -> [framed] {"ok":true,"job_id":"<id>","status":"READY"}
```

- `size` is the number of raw bytes, `sha256` the lowercase hex SHA-256 digest of those bytes.
- The filename must exactly match the name registered in the REST job.
- Maximum input file size: **10 MiB** (10 x 1024 x 1024 bytes). A file of exactly this size is accepted, a
  larger one is rejected before any byte is read.
- The server reads exactly `size` bytes in 4096-byte chunks, writes them to `DATA_DIR/jobs/<job_id>/<filename>`
  and computes the SHA-256 while receiving. The job becomes READY only if all bytes arrived and the digest
  matches.
- A rejected upload receives `{"ok": false, "error": {"code", "message"}}`. If the transfer fails or the client
  disconnects, the partial file is deleted and the job stays `WAITING_FOR_UPLOAD`, so the client may retry.
- Only a job in `WAITING_FOR_UPLOAD` accepts an upload, and only one upload per job can run at a time.

Note: when an upload is rejected before its bytes are read (for example a file larger than 10 MiB), the server
sends the framed error and closes the connection while the client is still sending. On Windows the client
then sees a connection reset instead of the error message. The rejection is recorded in `file_service.log`, and
T05 shows the framed error by sending only the header.

### Download

```
client -> [framed] {"action":"DOWNLOAD","job_id":"<id>","report_filename":"text_report.json"}
server -> [framed] {"ok":true,"filename":"text_report.json","size":57,"sha256":"<hex-digest>"}
server -> exactly size raw bytes
```

Only the report of a COMPLETED job can be downloaded, and only under the name the worker returned. Otherwise
the server replies with a framed error (`REPORT_NOT_AVAILABLE`, `REPORT_NOT_FOUND`). The client verifies the
size and SHA-256 of the received report.

### TCP error codes

`JOB_NOT_FOUND`, `FILENAME_MISMATCH`, `INVALID_SIZE`, `FILE_TOO_LARGE`, `INVALID_SHA256`, `INVALID_STATE`,
`HASH_MISMATCH`, `REPORT_NOT_AVAILABLE`, `REPORT_NOT_FOUND`, `INVALID_ACTION`, and from the framing layer
`MESSAGE_TOO_LARGE`, `INVALID_MESSAGE`, `INVALID_JSON`. Malformed control messages get a framed error and only
that connection ends; the service keeps running.

## 6. RPC worker (port 5002)

The REST API sends one RPC request per TCP connection to the worker, using the same 4-byte length + JSON
framing. A normal Python function call is not used.

```
request:  {"request_id":"<id>","job_id":"<id>","operation":"text_report","input_file":"jobs/<id>/notes.txt"}
success:  {"request_id":"<id>","ok":true,"result":{...},"report_filename":"text_report.json"}
failure:  {"request_id":"<id>","ok":false,"error":{"code":"INVALID_CSV","message":"..."}}
```

- `input_file` is a server-controlled path relative to `DATA_DIR`. The worker resolves it with
  `os.path.realpath` and rejects any path outside `DATA_DIR/jobs/<job_id>/` (`INVALID_PATH`), and any job id that
  is not 32 lowercase hex characters (`INVALID_JOB_ID`).
- The worker writes the report into the job directory and returns its basename. A partial report is removed
  if writing fails.
- The API checks that the reply's `request_id` matches its request (`INVALID_RPC_REPLY` otherwise). If the worker
  cannot be reached the job becomes FAILED with `WORKER_UNAVAILABLE`.
- Worker error codes: `UNKNOWN_OPERATION`, `INVALID_JOB_ID`, `INVALID_PATH`, `INVALID_ENCODING`,
  `INVALID_CSV`, `INTERNAL_ERROR`.

## 7. Files and logs

| What | Where |
|---|---|
| Input file of a job | `DATA_DIR/jobs/<job_id>/<filename>` |
| Report of a job | `DATA_DIR/jobs/<job_id>/text_report.json` or `csv_summary.json` |
| Logs | `DATA_DIR/logs/api_server.log`, `file_service.log`, `rpc_worker.log` |
| Downloaded reports (client) | `<current directory>/<job_id>_<report_filename>` |

`DATA_DIR` defaults to `data/` in the project directory. No database is used. Job state is kept in memory only
while `api_server.py` is running; it is not restored after a restart.

Each log line has a timestamp, level, event name, job id (when available) and details, and is also printed to
the console, for example:

```
2026-12-03 20:46:19,486 | WARNING | event=client_disconnected | job_id=a241895de9894aabaae04b4d46738e79 | action=UPLOAD
```

Logged events: `job_created`, `upload_accepted`, `upload_rejected`, `request_rejected`, `processing_started`,
`processing_completed`, `processing_failed`, `job_completed`, `job_failed`, `report_downloaded`,
`client_disconnected`, `server_error`, and the start events of each server.

## 8. Design notes

### Module responsibilities

| Module | Responsibility |
|---|---|
| `config.py` | Addresses, ports, `DATA_DIR`, size limits, path helpers |
| `framing.py` | 4-byte length + JSON framing: `send_message`, `recv_message`, `recv_exact` |
| `validation.py` | Filename, extension, SHA-256 and job id checks |
| `event_log.py` | Writes events to a log file per component and to the console |
| `jobs.py` | In-memory job registry protected by a lock |
| `api_server.py` | REST API (Flask); starts the TCP file service; calls the worker over RPC |
| `file_service.py` | TCP upload and download |
| `rpc_worker.py` | RPC server; dispatches approved operations and writes reports |
| `processors/` | Operation modules `text_report.py` and `csv_summary.py`, operation list, `ProcessingError` |
| `client.py` | Command-line client for the full workflow |

The operation modules are separate from the REST, file-transfer and RPC server code.

### Job status transitions

```
WAITING_FOR_UPLOAD --(upload verified)--> READY --(POST /run)--> PROCESSING --> COMPLETED
                                                                           \--> FAILED
```

- A rejected or interrupted upload leaves the job in `WAITING_FOR_UPLOAD` and removes any partial file.
- A job can be run only once and only from READY; every other run request returns 409.

### JSON message formats

REST bodies, TCP control messages and RPC messages are all JSON objects (formats in sections 4-6). `pickle` and
`eval` are not used; file contents travel only as raw bytes over the TCP file service, never inside JSON or as
Base64.

### Concurrency

- All three servers handle every connection in its own thread: the file service and the worker use
  `socketserver.ThreadingMixIn` + `TCPServer`, and Flask runs each HTTP request in its own thread. A slow or
  disconnected client only affects its own thread.
- `POST /run` returns 202 immediately and calls the worker in a background thread, so the API is never blocked
  by processing. The worker processes several requests at the same time.
- The job registry (`jobs.py`) is shared by the REST threads, the file-service threads and the background
  worker calls. Every read and write goes through a `threading.Lock`. A check and the change it depends on are
  done inside the same lock:
  - `change_status(job_id, "READY", "PROCESSING")` lets only one of two simultaneous run requests start the job.
  - `start_upload` / `end_upload` reserve a `WAITING_FOR_UPLOAD` job for one upload at a time, so two
    simultaneous uploads cannot write the same file.
- `get_job` returns a copy, so no thread changes a job outside the lock.
- Each job has its own directory named by a random `uuid4` job id, so files of different jobs are never mixed.

### Operation dispatch (allowlist)

The client can only choose an operation name from `GET /api/operations`. The REST API rejects unknown names, and
the worker dispatches with a fixed `if/elif` registry (`rpc_dispatch`) to the functions in the `processors`
package; any other name returns `UNKNOWN_OPERATION`. No module path, Python code or function name is accepted
from the network, and uploaded files are never executed.

### Error handling

- REST: every error is a JSON `{"error": {code, message}}` with the matching HTTP status; Flask's own 404, 405 and
  500 pages are replaced with the same JSON shape, and server errors are logged instead of shown.
- TCP: rejected requests receive a framed `{ok: false, error}`; disconnections are logged and only end that
  connection; failed uploads delete their partial file.
- RPC: processing errors (`ProcessingError`) become `{ok: false, error}` replies; the API records the job as
  FAILED with that error, which the client sees through `GET /api/jobs/{job_id}` and `GET .../result` (422).

## 9. Test evidence

The scenarios were run manually in separate terminals, with `rpc_worker.py` and `api_server.py` running on the
default ports. T01-T04 and T06 use `client.py`. The invalid requests of T05 and the interrupted upload of T07
cannot be produced by a correct client, so they were sent by hand from the Python interactive shell with
`requests` and the project's `framing.py`. The screenshots are in `evidence/`:

| Screenshot | Shows |
|---|---|
| `00_servers_started.png` | Worker on 5002, file service on 5001 and REST API on 5000 started |
| `T01-T04_client_runs.png` | Full client runs for `text_report` and `csv_summary` (T01-T04); `Get-FileHash` of the local and the stored input file give the same SHA-256 (T02) |
| `T03_server_logs.png` | Worker and API console logs of both jobs next to the client output (T03) |
| `T05_rest_errors.png` | Unknown operation and unsupported extension (T05) |
| `T05_unknown_job.png` | Unknown job returns `JOB_NOT_FOUND` (T05) |
| `T05_other_errors.png` | Run before upload (409), oversized file, hash mismatch, malformed REST JSON, malformed TCP JSON, API still available (T05) |
| `T06_concurrent_clients.png` | Two clients started at the same time in two terminals, and the two job directories each holding only their own files (T06) |
| `T07_disconnect.png` | Upload interrupted after 300000 of 1000000 bytes: no file left, job still `WAITING_FOR_UPLOAD`, API still available (T07) |
| `T07_api_console.png` | `client_disconnected` event for the same job on the server console (T07) |
| `T07_log_file.png` | The same `client_disconnected` event in `data/logs/file_service.log` (T07) |

Flask returns JSON keys in alphabetical order, so the REST result and the downloaded report show the same keys
in a different order; their content is identical (see `T01-T04_client_runs.png`).
