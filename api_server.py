import os
import socket
import threading
import uuid
from flask import Flask, request, jsonify
import config
import jobs
import file_service
from event_log import EventLogger
from framing import send_message, recv_message
from processors import OPERATIONS, OPERATIONS_BY_NAME
from validation import check_filename, has_extension

app = Flask(__name__)
log = EventLogger("api_server")

#I need to use it a few times so to avoid repetition I'll go with a func
#status is used before so I'll continue with http_code
def error(http_code, code, message, **extra):
    body = {"error": {"code": code, "message": message}}
    body.update(extra)
    return jsonify(body), http_code

#api sends rpc request to the worker over tcp and records COMPLETED or FAILED
def call_worker(job):
    job_id = job["job_id"]
    rpc_request = {"request_id": uuid.uuid4().hex, "job_id": job_id, "operation": job["operation"],
                   "input_file": f"jobs/{job_id}/{job['filename']}"}
    try:
        with socket.create_connection((config.WORKER_HOST, config.RPC_PORT)) as sock:
            send_message(sock, rpc_request)
            reply = recv_message(sock)
    except Exception as e:
        jobs.update_job(job_id, status="FAILED",
                        error={"code": "WORKER_UNAVAILABLE", "message": "RPC worker could not be reached"})
        log.error("job_failed", job_id, code="WORKER_UNAVAILABLE", error=e)
        return
    #reply must belong to this request
    if reply.get("request_id") != rpc_request["request_id"]:
        jobs.update_job(job_id, status="FAILED",
                        error={"code": "INVALID_RPC_REPLY", "message": "RPC reply has a different request id"})
        log.error("job_failed", job_id, code="INVALID_RPC_REPLY")
    elif reply.get("ok"):
        jobs.update_job(job_id, status="COMPLETED", result=reply.get("result"),
                        report_filename=reply.get("report_filename"))
        log.event("job_completed", job_id, report=reply.get("report_filename"))
    else:
        jobs.update_job(job_id, status="FAILED", error=reply.get("error"))
        log.error("job_failed", job_id, error=reply.get("error"))

@app.route("/api/operations", methods=["GET"])
def list_operations():
    return jsonify(operations=OPERATIONS)

@app.route("/api/jobs", methods=["POST"])
def create_job():
    data = request.get_json(silent=True)  #silent: invalid JSON gives none instead of html error page
    if not isinstance(data, dict):
        return error(400, "INVALID_REQUEST", "Request body must be a JSON object")
    operation = data.get("operation")
    filename = data.get("filename")
    if not isinstance(operation, str) or operation not in OPERATIONS_BY_NAME:
        return error(400, "UNKNOWN_OPERATION", "Unknown operation")
    problem = check_filename(filename)
    if problem:
        return error(400, "INVALID_FILENAME", problem)
    extension = OPERATIONS_BY_NAME[operation]["extension"]
    if not has_extension(filename, extension):
        return error(400, "INVALID_FILENAME", f"{operation} accepts only {extension} files")

    job = jobs.create_job(operation, filename)
    os.makedirs(config.job_dir(job["job_id"]), exist_ok=True)
    log.event("job_created", job["job_id"], operation=operation, filename=filename)
    return jsonify(job_id=job["job_id"], status=job["status"]), 201

@app.route("/api/jobs/<job_id>/run", methods=["POST"])
def run_job(job_id):
    job = jobs.get_job(job_id)
    if job is None:
        return error(404, "JOB_NOT_FOUND", "Job not found")
    #job may be run only once and only from READY
    if not jobs.change_status(job_id, "READY", "PROCESSING"):
        return error(409, "JOB_NOT_READY", "The job must be READY before processing.",
                     job_id=job_id, status=jobs.get_job(job_id)["status"])
    log.event("processing_started", job_id, operation=job["operation"])
    #start processing in a background task and return 202(which is not finished yet still processing)
    threading.Thread(target=call_worker, args=(job,), daemon=True).start()
    return jsonify(job_id=job_id, status="PROCESSING"), 202

@app.route("/api/jobs/<job_id>", methods=["GET"])
def get_job(job_id):
    job = jobs.get_job(job_id)
    if job is None:
        return error(404, "JOB_NOT_FOUND", "Job not found")
    return jsonify(job_id=job_id, operation=job["operation"], filename=job["filename"],
                   status=job["status"], error=job["error"])

@app.route("/api/jobs/<job_id>/result", methods=["GET"])
def get_result(job_id):
    job = jobs.get_job(job_id)
    if job is None:
        return error(404, "JOB_NOT_FOUND", "Job not found")
    status = job["status"]
    if status == "COMPLETED":
        return jsonify(job_id=job_id, status=status, result=job["result"],
                       report_filename=job["report_filename"])
    if status == "PROCESSING":
        return jsonify(job_id=job_id, status=status), 202
    if status == "FAILED":
        return jsonify(error=job["error"], job_id=job_id, status=status), 422
    return error(409, "JOB_NOT_COMPLETED", "The job has not been processed yet",
                 job_id=job_id, status=status)

#Replaced error pages with json formats so client won't see flask html error page
@app.errorhandler(404)
def not_found(e):
    return error(404, "NOT_FOUND", "Resource not found")

@app.errorhandler(405)
def method_not_allowed(e):
    return error(405, "METHOD_NOT_ALLOWED", "Method not allowed")

@app.errorhandler(500)
def internal_error(e):
    log.error("server_error", error=getattr(e, "original_exception", e))
    return error(500, "INTERNAL_ERROR", "Internal server error")

if __name__ == "__main__":
    server = file_service.ThreadedTCPServer((config.BIND_HOST, config.FILE_PORT),
                                            file_service.ThreadedTCPRequestHandler)
    server_thread = threading.Thread(target=server.serve_forever, name="Server Thread")
    server_thread.daemon = True
    server_thread.start()
    log.event("file_service_started", host=config.BIND_HOST, port=config.FILE_PORT)

    log.event("api_started", host=config.BIND_HOST, port=config.API_PORT)
    app.run(host=config.BIND_HOST, port=config.API_PORT)
