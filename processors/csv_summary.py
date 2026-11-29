import csv
import io
import math
from decimal import Decimal, ROUND_HALF_UP, localcontext
from config import MAX_FILE_SIZE
from processors.errors import ProcessingError

csv.field_size_limit(MAX_FILE_SIZE)

#return a decimal for a finite number otherwise none
def _to_number(cell):
    try:
        number = float(cell)
    except ValueError:
        return None
    if not math.isfinite(number):
        return None
    return Decimal(cell)


def process(path):
    with open(path, "rb") as f:
        raw = f.read()
    try:
        text = raw.decode("utf-8-sig")  #optional UTF-8 BOM is allowed
    except UnicodeDecodeError:
        raise ProcessingError("INVALID_ENCODING", "File is not valid UTF-8")
    try:
        # standard CSV: quoted fields and escaped delimiters
        records = [row for row in csv.reader(io.StringIO(text, newline=""))
                   if len(row) > 0]  #ignore blank records
    except csv.Error as e:
        raise ProcessingError("INVALID_CSV", f"Malformed CSV: {e}")

    if not records:
        raise ProcessingError("INVALID_CSV", "CSV file has no header row")

    header = [name.strip() for name in records[0]]
    if any(name == "" for name in header):
        raise ProcessingError("INVALID_CSV", "Header contains an empty column name")
    if len(set(header)) != len(header):
        raise ProcessingError("INVALID_CSV", "Header contains duplicate column names")

    data_rows = records[1:]
    for index, row in enumerate(data_rows, start=2):
        if len(row) != len(header):
            raise ProcessingError(
                "INVALID_CSV",
                f"Record {index} has {len(row)} fields, header has {len(header)}")

    columns = []
    for col, name in enumerate(header):
        values = [row[col].strip() for row in data_rows]
        non_empty = [v for v in values if v != ""]
        numbers = [_to_number(v) for v in non_empty]

        if non_empty and all(n is not None for n in numbers):
            with localcontext() as ctx:
                ctx.prec = 1000  #exact sum for any finite float-range value
                mean = (sum(numbers) / len(numbers)).quantize(Decimal("0.01"),
                                                             rounding=ROUND_HALF_UP)
            columns.append({
                "name": name,
                "value_count": len(numbers),
                "min": float(min(numbers)),
                "max": float(max(numbers)),
                "mean": float(mean),
            })
        else:
            columns.append({"name": name, "non_empty_count": len(non_empty)})

    return {"data_row_count": len(data_rows), "columns": columns}
