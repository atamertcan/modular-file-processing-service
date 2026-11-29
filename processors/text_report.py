from processors.errors import ProcessingError

def process(path):
    #open in read byte mode 
    with open(path, "rb") as f:
        raw = f.read()

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ProcessingError("INVALID_ENCODING", "File is not valid UTF-8")

    return {
        "character_count": len(text),         # Unicode characters after UTF-8 decoding
        "word_count": len(text.split()),      # whitespace-separated tokens
        "line_count": len(text.splitlines()),  # an empty file has zero lines
    }
