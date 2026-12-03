import threading
import uuid

_jobs = {}
#protect shared job state under concurrent updates(classical lock) 
_lock = threading.Lock()

def create_job(operation, filename):
    job = {"job_id": uuid.uuid4().hex, "operation": operation, "filename": filename,
           "status": "WAITING_FOR_UPLOAD", "result": None, "report_filename": None, "error": None,
           "uploading": False}
    with _lock:
        _jobs[job["job_id"]] = job
    return dict(job)

#returns a copy or none for an unknown job
def get_job(job_id):
    if not isinstance(job_id, str):
        return None
    with _lock:
        job = _jobs.get(job_id)
        return dict(job) if job else None

def update_job(job_id, **fields):
    with _lock:
        _jobs[job_id].update(fields)

#sets the new status only if the job is still in the old one so a job runs only once
def change_status(job_id, old, new):
    with _lock:
        job = _jobs.get(job_id)
        if job is None or job["status"] != old:
            return False
        job["status"] = new
        return True

#start and end upload funcs are there to prevent race condition. It's different from change status because the upload operation is a process
#reserves the job for a single upload while it is WAITING_FOR_UPLOAD, so two uploads never share one file
def start_upload(job_id):
    with _lock:
        job = _jobs.get(job_id)
        if job is None or job["status"] != "WAITING_FOR_UPLOAD" or job["uploading"]:
            return False
        job["uploading"] = True
        return True

#releases the reservation only a successful upload makes the job READY
def end_upload(job_id, success):
    with _lock:
        job = _jobs[job_id]
        job["uploading"] = False
        if success:
            job["status"] = "READY"
