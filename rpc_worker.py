import json
import os
import socketserver
import config
from event_log import EventLogger
from framing import send_message, recv_message, FramingError, ConnectionClosed
from processors import text_report, csv_summary, report_filename
from processors.errors import ProcessingError
from validation import JOB_ID_RE

log = EventLogger("rpc_worker")

#fixed registry of approved operations, error must be {code, message}
def rpc_dispatch(command, args):
    if command == "text_report":
        return text_report.process(args)
    elif command == "csv_summary":
        return csv_summary.process(args)
    else:
        raise ProcessingError("UNKNOWN_OPERATION", "Unknown operation")

#reject any path that resolves outside DATA_DIR/jobs/<job_id>/
def resolve_input(job_id, input_file):
    if not JOB_ID_RE.fullmatch(job_id):
        raise ProcessingError("INVALID_JOB_ID", "Invalid job id")
    job_path = os.path.realpath(config.job_dir(job_id))
    file_path = os.path.realpath(os.path.join(config.DATA_DIR, input_file))
    if not file_path.startswith(job_path + os.sep):
        raise ProcessingError("INVALID_PATH", "Input file is outside the job directory")
    return file_path

#write the report into the job directory, remove a partial report on failure
def write_report(job_id, operation, result):
    name = report_filename(operation)
    path = os.path.join(config.job_dir(job_id), name)
    try:
        with open(path, "wb") as f:
            f.write(json.dumps(result).encode("utf-8"))
    except Exception:
        if os.path.exists(path):
            os.remove(path)
        raise
    return name

#one thread per connection and uses funcs above
class ThreadedTCPRequestHandler(socketserver.BaseRequestHandler):
    def handle(self):
        request_id = None
        job_id = None
        try:
            request = recv_message(self.request)
            request_id = request.get("request_id")
            job_id = request.get("job_id")
            operation = request.get("operation")
            path = resolve_input(job_id, request.get("input_file"))
            log.event("processing_started", job_id, operation=operation)
            result = rpc_dispatch(operation, path)
            report = write_report(job_id, operation, result)
            log.event("processing_completed", job_id, operation=operation, report=report)
            send_message(self.request, {"request_id": request_id, "ok": True,
                                        "result": result, "report_filename": report})
        except (ProcessingError, FramingError) as e:
            log.error("processing_failed", job_id, code=e.code, message=e.message)
            send_message(self.request, {"request_id": request_id, "ok": False,
                                        "error": {"code": e.code, "message": e.message}})
        except (ConnectionClosed, ConnectionResetError):
            log.warning("client_disconnected", job_id)
        except Exception as e:
            log.error("server_error", job_id, error=e)
            send_message(self.request, {"request_id": request_id, "ok": False,
                                        "error": {"code": "INTERNAL_ERROR", "message": str(e)}})

#it looks like empty but it adds core logic which is TCP with one thread per connection
class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    pass

if __name__ == "__main__":
    server = ThreadedTCPServer((config.BIND_HOST, config.RPC_PORT), ThreadedTCPRequestHandler)
    log.event("worker_started", host=config.BIND_HOST, port=config.RPC_PORT)
    server.serve_forever()
