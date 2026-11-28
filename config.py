import os

#project directory
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

#every server uses same DATA_DIR
DATA_DIR = os.path.abspath(os.environ.get("DATA_DIR", os.path.join(BASE_DIR, "data")))

#127.0.0.1 for this pc, 0.0.0.0 for clients on other computers
BIND_HOST = os.environ.get("BIND_HOST", "127.0.0.1")

API_PORT = int(os.environ.get("API_PORT", 5000)) #REST API (Flask)
FILE_PORT = int(os.environ.get("FILE_PORT", 5001)) #TCP file-transfer service
RPC_PORT = int(os.environ.get("RPC_PORT", 5002)) #RPC
MONITOR_PORT = int(os.environ.get("MONITOR_PORT", 5003)) #monitor

#address the REST API uses to reach the RPC worker
WORKER_HOST = os.environ.get("WORKER_HOST", "127.0.0.1")

MAX_FILE_SIZE = 10 * 1024 * 1024 #10mb max
MAX_MESSAGE_SIZE = 64 * 1024 # 64kb max
CHUNK_SIZE = 4096

SOCKET_TIMEOUT = 30
RPC_TIMEOUT = 120

#for path
def jobs_dir():
    return os.path.join(DATA_DIR, "jobs")

def job_dir(job_id):
    return os.path.join(DATA_DIR, "jobs", job_id)

def logs_dir():
    return os.path.join(DATA_DIR, "logs")
