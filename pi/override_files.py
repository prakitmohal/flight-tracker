import csv
from pathlib import Path
from tempfile import NamedTemporaryFile


def _split_registrations(source, regional):
    with source.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, restval="")
        if reader.fieldnames != ["reg", "operator", "brand", "override", "logo_key"]:
            return
        partners, custom = [], []
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"Invalid registration row at line {reader.line_num}")
            reg, operator, brand, name, logo = row.values()
            if operator or brand:
                partners.append([reg, operator, brand])
            if name or logo or not (operator or brand):
                custom.append([reg, name, logo])

    # Allow a retry after interruption, but never overwrite independent edits.
    rows = [["reg", "operator", "brand"], *partners]
    if regional.exists():
        with regional.open(encoding="utf-8-sig", newline="") as f:
            existing = list(csv.reader(f))
        if existing != rows and existing != rows[:1]:
            raise ValueError(f"Cannot split {source} into an existing {regional}")
    for path, data in ((regional, rows), (source, [["reg", "name", "logo"], *custom])):
        with NamedTemporaryFile(mode="w", dir=path.parent, suffix=".csv",
                                encoding="utf-8", newline="", delete=False) as tmp:
            csv.writer(tmp).writerows(data)
        Path(tmp.name).replace(path)


def prepare_overrides(root):
    directory = root / "overrides"
    directory.mkdir(exist_ok=True)
    for stem in ("aircraftName", "branding"):
        path = directory / f"{stem}.csv"
        if not path.exists():
            example = Path(__file__).parent / "overrides" / f"{stem}.example.csv"
            defaults = example.read_bytes()
            with path.open("xb") as target:
                target.write(defaults)
    for old_name, name, header in (
        ("reglist.csv", "registration.csv", "reg,name,logo"),
        (None, "regional.csv", "reg,operator,brand"),
        ("flightOverride.csv", "flightNumber.csv", "callsign,flight"),
        ("routeOverride.csv", "airportCode.csv", "code,override"),
    ):
        target = directory / name
        if not target.exists():
            if old_name and (root / old_name).is_file():
                (root / old_name).rename(target)
            else:
                with target.open("x", encoding="utf-8", newline="") as f:
                    f.write(header + "\n")
        if name == "registration.csv":
            _split_registrations(target, directory / "regional.csv")
    return directory


OVERRIDES = prepare_overrides(Path(__file__).resolve().parent)


def read_rows(path, fields, *, optional=()):
    """Validate a complete CSV before replacing any live data."""
    try:
        f = path.open(encoding="utf-8-sig", newline="")
    except FileNotFoundError:
        return
    with f:
        reader = csv.DictReader(f, strict=True)
        reader.fieldnames = [key.strip().lower() for key in reader.fieldnames or []]
        if not all(key in reader.fieldnames for key in fields):
            raise ValueError(f"expected columns {', '.join(fields)}")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"incomplete or extra fields on line {reader.line_num}")
            yield {key: row.get(key, "").strip() for key in (*fields, *optional)}
