from pathlib import Path

from .validate_contract import validate_contract
from ..utils import read_json


def task_contract_schema_path():
    return Path(__file__).resolve().parents[1] / "schemas" / "task_contract.schema.json"


def load_task_contract_schema():
    return read_json(task_contract_schema_path())


def validate_task_contract_file(path):
    return validate_contract(path)
