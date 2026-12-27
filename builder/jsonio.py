"""Lettura e scrittura dei file JSON dei contenuti."""
import json
from pathlib import Path


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    path.write_text(dumps(data) + "\n", encoding="utf-8", newline="\n")  # anche su Windows: niente \r\n


def dumps(data, indent: str = "") -> str:
    """JSON leggibile ma compatto: le liste brevi di valori semplici (coordinate, scritte, poligoni) restano su una riga."""
    one_line = json.dumps(data, ensure_ascii=False, separators=(", ", ": "))
    simple = lambda v: not isinstance(v, (dict, list)) or (isinstance(v, list) and all(not isinstance(x, (dict, list)) for x in v))
    if not isinstance(data, (dict, list)) or (isinstance(data, list) and all(simple(v) for v in data) and len(one_line) <= 400):
        return one_line
    inner = indent + "  "
    if isinstance(data, list):
        if not data:
            return "[]"
        return "[\n" + ",\n".join(inner + dumps(v, inner) for v in data) + "\n" + indent + "]"
    if not data:
        return "{}"
    return "{\n" + ",\n".join(f"{inner}{json.dumps(k, ensure_ascii=False)}: {dumps(v, inner)}" for k, v in data.items()) + "\n" + indent + "}"
