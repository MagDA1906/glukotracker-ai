class DatasetNotFoundError(Exception):
    def __init__(self) -> None:
        super().__init__("Dataset not found")
