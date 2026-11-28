import logging
import os
from datetime import datetime
import config

#functions that want to receive every event
_listeners = []

def add_listener(callback):
    _listeners.append(callback)

class EventLogger:
    def __init__(self, component):
        os.makedirs(config.logs_dir(), exist_ok=True) #create data/logs if it does not exist
        self.path = os.path.join(config.logs_dir(), f"{component}.log") #for example it will be something like data/logs/api_server.log
        self.logger = logging.getLogger(component) #one logger per component name
        self.logger.setLevel(logging.INFO) #record INFO, WARNING and ERROR
        self.logger.propagate = False
        if not self.logger.handlers: #add the outputs only once
            fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s")
            file_handler = logging.FileHandler(self.path, encoding="utf-8") #for file output
            file_handler.setFormatter(fmt)
            console = logging.StreamHandler() #for console output
            console.setFormatter(fmt)
            self.logger.addHandler(file_handler)
            self.logger.addHandler(console)

    #creates message part of formatter
    def event(self, event, job_id=None, level=logging.INFO, **details):
        parts = [f"event={event}"]
        if job_id:
            parts.append(f"job_id={job_id}")
        parts += [f"{key}={value}" for key, value in details.items()]
        self.logger.log(level, " | ".join(parts))

        #the same event as a dict, so the monitor can send it as JSON
        record = {"time": datetime.now().isoformat(timespec="seconds"),
                  "level": logging.getLevelName(level), "event": event, "job_id": job_id}
        record.update({key: str(value) for key, value in details.items()})
        for callback in _listeners:
            try:
                callback(record)
            except Exception:
                pass

    #shortcuts for the WARNING and ERROR levels
    def error(self, event, job_id=None, **details):
        self.event(event, job_id, level=logging.ERROR, **details)

    def warning(self, event, job_id=None, **details):
        self.event(event, job_id, level=logging.WARNING, **details)
