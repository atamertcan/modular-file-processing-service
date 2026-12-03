import hashlib
import os
import socketserver

import config
import jobs
from event_log import EventLogger
from framing import send_message, recv_message, FramingError, ConnectionClosed
from validation import SHA256_RE, is_int

log = EventLogger("file_service")


#rejected upload/download request that becomes {ok: false, error: {code, message}}
class TransferError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


# spec: {action:"UPLOAD", job_id, filename, size, sha256} + exactly size raw bytes
def upload(channel, header):
    job_id = header.get("job_id")
    filename = header.get("filename")
    size = header.get("size")
    sha256 = header.get("sha256")

    job = jobs.get_job(job_id)
    if job is None:
        raise TransferError("JOB_NOT_FOUND", "Job not found")
    if filename != job["filename"]:
        raise TransferError("FILENAME_MISMATCH", "Filename does not match the registered filename")
    if not is_int(size) or size < 0:
        raise TransferError("INVALID_SIZE", "size must be a non-negative integer")
    if size > config.MAX_FILE_SIZE:
        raise TransferError("FILE_TOO_LARGE", "File exceeds the 10 MiB limit")
    if not isinstance(sha256, str) or not SHA256_RE.fullmatch(sha256):
        raise TransferError("INVALID_SHA256", "sha256 must be 64 lowercase hex characters")
    # spec: protect shared job state -> only a WAITING_FOR_UPLOAD job, and only one upload at a time
    if not jobs.start_upload(job_id):
        raise TransferError("INVALID_STATE", "Job is not waiting for an upload")

    path = os.path.join(config.job_dir(job_id), filename)
    digest = hashlib.sha256()
    received = 0
    try:
        # from course: Week10/08a-tls-file-server.py -> open(..., "wb"), data = conn.recv(4096), f.write(data)
        #   changed: stop after exactly size bytes instead of waiting for the connection to close
        with open(path, "wb") as f:
            while received < size:
                data = channel.recv(min(config.CHUNK_SIZE, size - received))
                if not data:
                    raise ConnectionClosed(received)
                f.write(data)
                digest.update(data)
                received += len(data)
        if digest.hexdigest() != sha256:
            raise TransferError("HASH_MISMATCH", "SHA-256 digest does not match the received bytes")
    except Exception:
        # spec: a failed or interrupted transfer must not leave a file, the job stays WAITING_FOR_UPLOAD
        if os.path.exists(path):
            os.remove(path)
        jobs.end_upload(job_id, success=False)
        raise

    jobs.end_upload(job_id, success=True)
    log.event("upload_accepted", job_id, filename=filename, size=size)
    send_message(channel, {"ok": True, "job_id": job_id, "status": "READY"})


# spec: {action:"DOWNLOAD", job_id, report_filename} -> {ok, filename, size, sha256} + raw bytes
def download(channel, header):
    job_id = header.get("job_id")
    report = header.get("report_filename")

    job = jobs.get_job(job_id)
    if job is None:
        raise TransferError("JOB_NOT_FOUND", "Job not found")
    if job["status"] != "COMPLETED":
        raise TransferError("REPORT_NOT_AVAILABLE", "Job has no report yet")
    if report != job["report_filename"]:
        raise TransferError("REPORT_NOT_FOUND", "Unknown report filename")

    path = os.path.join(config.job_dir(job_id), report)
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(config.CHUNK_SIZE):
            digest.update(chunk)
    send_message(channel, {"ok": True, "filename": report,
                           "size": os.path.getsize(path), "sha256": digest.hexdigest()})
    # from course: Week10/08b-tls-file-client.py -> while chunk := f.read(4096): ssock.sendall(chunk)
    with open(path, "rb") as f:
        while chunk := f.read(config.CHUNK_SIZE):
            channel.sendall(chunk)
    log.event("report_downloaded", job_id, report=report)


# from course: 09.10.2026/02-ThreadingMixIn.py ThreadedTCPRequestHandler (one thread per connection)
class ThreadedTCPRequestHandler(socketserver.BaseRequestHandler):
    def handle(self):
        job_id = None
        action = None
        try:
            # spec: one upload or download operation per TCP connection
            header = recv_message(self.request)
            job_id = header.get("job_id")
            action = header.get("action")
            if action == "UPLOAD":
                upload(self.request, header)
            elif action == "DOWNLOAD":
                download(self.request, header)
            else:
                raise TransferError("INVALID_ACTION", "action must be UPLOAD or DOWNLOAD")
        except (TransferError, FramingError) as e:
            log.warning("upload_rejected" if action == "UPLOAD" else "request_rejected",
                        job_id, action=action, code=e.code, message=e.message)
            send_message(self.request, {"ok": False, "error": {"code": e.code, "message": e.message}})
        # from course: Week10/08a-tls-file-server.py except ConnectionResetError
        except (ConnectionClosed, ConnectionResetError):
            log.warning("client_disconnected", job_id, action=action)
        except Exception as e:
            log.error("server_error", job_id, action=action, error=e)
            send_message(self.request, {"ok": False,
                                        "error": {"code": "INTERNAL_ERROR", "message": str(e)}})


#it looks like empty but it adds core logic which is TCP with one thread per connection(same as rpc_worker)
class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    pass
