"""Bounded readers for the research CSV and XML upload schemas."""

import csv
import io
import math
import re
from dataclasses import dataclass
from xml.etree.ElementTree import TreeBuilder
from xml.parsers import expat


MAX_FILE_BYTES = 512 * 1024
NATIVE_FILE_BYTES = 2 * 1024 * 1024
MAX_SAMPLES = 5000
MAX_LEADS = 12
XML_NAMESPACE = "urn:ecg-research:waveform:1"
TIME_COLUMNS = {"time_s": 1.0, "time_ms": 0.001}
DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
LEAD_NAME = re.compile(r"[A-Za-z][A-Za-z0-9]{0,15}")


class UploadError(ValueError):
    def __init__(self, code, message, status="invalid_input", http_status=400):
        super().__init__(message)
        self.code = code
        self.status = status
        self.http_status = http_status


@dataclass
class Waveform:
    samples: list
    channels: list
    units: list
    sample_rate_hz: float
    input_mode: str
    timing: dict


def _number(cell, location):
    cell = cell.strip()
    if len(cell) > 64 or not DECIMAL.fullmatch(cell):
        raise UploadError("invalid_numeric_cell", f"Enter a finite decimal number in {location}.")
    number = float(cell)
    if not math.isfinite(number):
        raise UploadError("nonfinite_signal", f"The number in {location} is outside the finite range.")
    return number


def sampling_rate(value, location):
    rate = _number(value, location)
    if rate <= 0:
        raise UploadError("invalid_sample_rate", f"Enter a positive sampling rate in {location}.")
    return rate


def _check_leads(names):
    if not 1 <= len(names) <= MAX_LEADS or any(not LEAD_NAME.fullmatch(name) for name in names):
        raise UploadError("invalid_lead_columns", "Provide 1 to 12 named ECG leads with one column per lead.")
    if len(set(name.upper() for name in names)) != len(names):
        raise UploadError("duplicate_leads", "Each lead name must appear only once.")


def _sample_row(cells, width, location):
    if len(cells) != width:
        raise UploadError("inconsistent_sample_width", f"Expected {width} values in {location}.")
    return [_number(cell, f"{location}, column {i}") for i, cell in enumerate(cells, 1)]


def read_csv(text, *, rate, mode, unit):
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = [cell.strip() for cell in next(reader, [])]
        time_column = header[0].lower() if header and header[0].lower() in TIME_COLUMNS else None
        channels = header[1:] if time_column else header
        _check_leads(channels)
        samples = []
        origin = previous = None
        period = 1.0 / rate if time_column and rate >= 1.0 else None
        if time_column and period is None:
            raise UploadError("unexpected_sample_rate", "Supply the checkpoint's native sampling rate.",
                              "unsupported_input", 422)
        for index, row in enumerate(reader):
            limit = MAX_SAMPLES if rate == 500 else 1000
            if index >= limit:
                raise UploadError("too_many_samples", f"Supply at most {limit} sample rows.", http_status=413)
            values = _sample_row(row, len(header), f"CSV row {reader.line_num}")
            if time_column:
                timestamp = values.pop(0) * TIME_COLUMNS[time_column]
                if index == 0:
                    origin = timestamp
                elif timestamp <= previous or not math.isclose(
                    timestamp - origin, index * period, abs_tol=max(1e-8, period * 1e-4), rel_tol=0,
                ):
                    raise UploadError("inconsistent_csv_timing",
                                      "Use strictly increasing timestamps on the declared sampling grid.")
                previous = timestamp
            samples.append(values)
    except csv.Error as exc:
        raise UploadError("malformed_csv", "Use a comma-separated header and valid CSV quoting.") from exc
    if not samples:
        raise UploadError("missing_samples", "Add waveform samples below the CSV header.")
    timing = {"basis": "declared_sample_rate"}
    if time_column:
        timing = {"basis": "validated_time_column", "column": time_column, "origin_seconds": origin}
    return Waveform(samples, channels, [unit] * len(channels), rate, mode, timing)


def _xml_tag(name):
    return f"{XML_NAMESPACE}|{name}"


def _bounded_xml(raw):
    tree = TreeBuilder()
    parser = expat.ParserCreate("UTF-8", namespace_separator="|")
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    depth = count = 0

    def start(name, attributes):
        nonlocal depth, count
        depth += 1
        count += 1
        if depth == 1 and name != _xml_tag("ecg"):
            raise UploadError("unsupported_xml_schema", f"Use the {XML_NAMESPACE} ECG namespace.",
                              "unsupported_input", 422)
        if depth > 3 or count > MAX_SAMPLES + MAX_LEADS + 3:
            raise UploadError("xml_resource_limit", "Use the documented ECG XML nesting and sample limits.")
        tree.start(name, attributes)

    def end(name):
        nonlocal depth
        tree.end(name)
        depth -= 1

    def forbidden(*args):
        raise UploadError("unsafe_xml_construct", "Remove XML document types, entity declarations and processing instructions.")

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = tree.data
    parser.StartDoctypeDeclHandler = forbidden
    parser.EntityDeclHandler = forbidden
    parser.ExternalEntityRefHandler = forbidden
    parser.ProcessingInstructionHandler = forbidden
    try:
        parser.Parse(raw, True)
        return tree.close()
    except expat.ExpatError as exc:
        raise UploadError("malformed_xml", f"Use well-formed XML (line {exc.lineno}).") from exc


def _xml_contents(element, name, attributes=(), *, leaf=False):
    if element.tag != _xml_tag(name):
        raise UploadError("unsupported_xml_schema", f"Expected a namespaced <{name}> element.",
                          "unsupported_input", 422)
    if set(element.attrib) != set(attributes) or (element.tail or "").strip() or (leaf and len(element)):
        raise UploadError("invalid_xml_structure", f"Check the attributes and contents of <{name}>.")


def read_xml(raw, *, rate, mode):
    root = _bounded_xml(raw)
    _xml_contents(root, "ecg", ("sample_rate_hz", "input_mode"))
    if len(root) != 2 or (root.text or "").strip():
        raise UploadError("invalid_xml_structure", "Supply exactly one <leads> followed by one <samples> in <ecg>.")
    if sampling_rate(root.attrib["sample_rate_hz"], "the XML sampling rate") != rate or root.attrib["input_mode"] != mode:
        raise UploadError("xml_metadata_mismatch", "The form's sampling rate and input mode must match the XML document.")
    leads, rows = root
    _xml_contents(leads, "leads")
    _xml_contents(rows, "samples")
    if (leads.text or "").strip() or (rows.text or "").strip():
        raise UploadError("invalid_xml_structure", "Put lead declarations and waveform values in their documented elements.")
    channels, units = [], []
    for lead in leads:
        _xml_contents(lead, "lead", ("name", "unit"), leaf=True)
        if (lead.text or "").strip():
            raise UploadError("invalid_xml_structure", "Declare each lead in an empty <lead> element.")
        channels.append(lead.attrib["name"])
        units.append(lead.attrib["unit"])
    _check_leads(channels)
    if not 1 <= len(rows) <= MAX_SAMPLES:
        raise UploadError("invalid_sample_count", f"Supply between 1 and {MAX_SAMPLES} XML samples.")
    samples = []
    for index, row in enumerate(rows, 1):
        _xml_contents(row, "sample", leaf=True)
        samples.append(_sample_row((row.text or "").split(), len(channels), f"XML sample {index}"))
    return Waveform(samples, channels, units, rate, mode, {"basis": "embedded_sample_rate"})


def read_upload(stream, *, format_name, rate, mode, unit=None):
    maximum = NATIVE_FILE_BYTES if rate == 500 else MAX_FILE_BYTES
    raw = stream.read(maximum + 1)
    if len(raw) > maximum:
        raise UploadError("file_too_large", f"File limit is {maximum // 1024} KiB at this rate.", http_status=413)
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UploadError("unsupported_text_encoding", "Save the waveform file as UTF-8.", "unsupported_input", 415) from exc
    if format_name == "csv":
        return read_csv(decoded, rate=rate, mode=mode, unit=unit)
    if format_name == "xml":
        return read_xml(raw, rate=rate, mode=mode)
    raise UploadError("unsupported_file_format", "Select CSV or ECG Research XML.", "unsupported_input", 415)
