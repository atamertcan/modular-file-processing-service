import argparse
import hashlib
import os
import socket
import time
import requests
import config
from framing import send_message, recv_message, FramingError, ConnectionClosed

#upload header
def upload(host, job_id, path, filename):
    size = os.path.getsize(path)
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(config.CHUNK_SIZE):
            digest.update(chunk)

    with socket.create_connection((host, config.FILE_PORT)) as sock:
        send_message(sock, {"action": "UPLOAD", "job_id": job_id, "filename": filename,
                            "size": size, "sha256": digest.hexdigest()})
        with open(path, "rb") as f:
            while chunk := f.read(config.CHUNK_SIZE):
                sock.sendall(chunk)
        return recv_message(sock)

#download {action, job_id, report_filename} -> {ok, filename, size, sha256} + raw bytes
def download(host, job_id, report_filename):
    with socket.create_connection((host, config.FILE_PORT)) as sock:
        send_message(sock, {"action": "DOWNLOAD", "job_id": job_id, "report_filename": report_filename})
        header = recv_message(sock)
        if not header.get("ok"):
            print("DOWNLOAD failed:", header)
            return

        #job id in the name so reports of different jobs do not overwrite each other
        save_path = f"{job_id}_{header['filename']}"
        size = header["size"]
        digest = hashlib.sha256()
        received = 0
        #stop after exactly size bytes instead of waiting for the connection to close
        with open(save_path, "wb") as f:
            while received < size:
                data = sock.recv(min(config.CHUNK_SIZE, size - received))
                if not data:
                    raise ConnectionClosed(received)
                f.write(data)
                digest.update(data)
                received += len(data)
    if digest.hexdigest() != header["sha256"]:
        os.remove(save_path)
        print("download failed: SHA-256 digest does not match the received bytes")
        return
    print(f"download -> saved {save_path} ({size} bytes, sha256 verified)")
    with open(save_path, encoding="utf-8") as f:
        print("Report content:", f.read())

def run_client(host, operation, path):
    api = f"http://{host}:{config.API_PORT}"
    filename = os.path.basename(path)

    #list the available operations
    response = requests.get(f"{api}/api/operations")
    print("GET /api/operations ->", response.status_code, response.json())

    #create a job
    response = requests.post(f"{api}/api/jobs", json={"operation": operation, "filename": filename})
    print("POST /api/jobs ->", response.status_code, response.json())
    if response.status_code != 201:
        return
    job_id = response.json()["job_id"]

    #upload the input file over TCP
    reply = upload(host, job_id, path, filename)
    print("UPLOAD ->", reply)
    if not reply.get("ok"):
        return

    #start processing
    response = requests.post(f"{api}/api/jobs/{job_id}/run")
    print(f"POST /api/jobs/{job_id}/run ->", response.status_code, response.json())
    if response.status_code != 202:
        return

    #poll the job status until processing ends, then get the result
    while True:
        response = requests.get(f"{api}/api/jobs/{job_id}")
        if response.json()["status"] != "PROCESSING":
            break
        time.sleep(0.5)
    print(f"GET /api/jobs/{job_id} ->", response.status_code, response.json())

    response = requests.get(f"{api}/api/jobs/{job_id}/result")
    print(f"GET /api/jobs/{job_id}/result ->", response.status_code, response.json())
    if response.status_code != 200:
        return

    #download the generated report over TCP
    download(host, job_id, response.json()["report_filename"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="File processing client")
    parser.add_argument("--host", action="store", dest="host", default="127.0.0.1")
    parser.add_argument("--operation", action="store", dest="operation", required=True)
    parser.add_argument("--file", action="store", dest="file", required=True)
    given_args = parser.parse_args()

    try:
        run_client(given_args.host, given_args.operation, given_args.file)
    except socket.error as e:
        print("Connection error: %s" % str(e))
    except (FramingError, ConnectionClosed) as e:
        print("Protocol error: %s" % str(e))
