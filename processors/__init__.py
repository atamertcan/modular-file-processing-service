from processors.errors import ProcessingError

OPERATIONS = [
    {"name": "text_report", "extension": ".txt", "description": "Text file statistics"},
    {"name": "csv_summary", "extension": ".csv", "description": "CSV column summary"},
]

OPERATIONS_BY_NAME = {op["name"]: op for op in OPERATIONS}

#organizes report names
def report_filename(operation):
    return f"{operation}.json"
