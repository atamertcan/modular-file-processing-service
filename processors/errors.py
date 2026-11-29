#controlled processing failure that becomes {code, message} error
class ProcessingError(Exception):

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message
