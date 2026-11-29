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
        "character_count": len(text),
        "word_count": len(text.split()),
        "line_count": len(text.splitlines()),
    }
