#!/usr/bin/env python3
"""
RDF triple pipeline for PostgreSQL schema metadata.

The script:
  1. reads an RDF mapping CSV;
  2. reads the real table/column structure from PostgreSQL information_schema;
  3. evaluates per-schema global variables declared by mapping rows with Mode = Def;
  4. generates only SQL statements that match the selected schema;
  5. executes them either into a PostgreSQL table with schema_name as 4th column,
     or into .n3 files.

Mapping CSV columns:
  Mode, Subject, Predicate, Object, DataType, Language, Table

Backward compatibility:
  - Hold is still accepted as an old name for Mode.
  - Blank Mode rows generate triples.
  - Mode = Def rows define global variables and are not required to contain
    Predicate or Object. If Subject is blank, the variable name is derived from
    the first selected column name in the Def query.

Def rows:
  - Subject may contain the variable name, e.g. #service.
  - Table contains a single-valued SQL source, e.g.
      select textvalue as service from $.parameters where name = 'db_schema_name'
  - The first row/first column is used as the value.
  - If Subject is blank, the column name is used as the variable name, prefixed
    with #, e.g. column alias service -> #service.

Variables:
  - Global variables are resolved per data schema.
  - Use them in patterns as {#service}, {#other_variable}, etc.
  - They may be used in Subject, Predicate, Object, DataType, Language, and Table.

N3 URI validation:
  - URI terms are emitted as <...>.
  - If an object is a URI generated from a bare data placeholder, e.g. {url},
    the runtime value is validated as an absolute URI.
  - Valid triples go to <schema>.n3.
  - Invalid object URI triples go to <schema>.errors.n3.
"""

from __future__ import annotations

__version__ = "2026-05-12-mode-def-no-subj-pred-obj-error"

import argparse
import csv
import getpass
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import urlparse

try:
    import psycopg  # psycopg v3
except ImportError:  # pragma: no cover
    psycopg = None

try:
    import psycopg2  # psycopg2
except ImportError:  # pragma: no cover
    psycopg2 = None

PREFIXES = {
    "": "https://data.semtech.lv/dss/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "dcterms": "http://purl.org/dc/terms/",
    "void": "http://rdfs.org/ns/void#",
    "sd": "http://www.w3.org/ns/sparql-service-description#",
    "obis": "https://data.semtech.lv/obis/",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
}

BARE_XSD_TYPES = {
    "string", "boolean", "integer", "int", "long", "decimal", "double",
    "float", "date", "dateTime", "time", "anyURI", "nonNegativeInteger",
}

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
VAR_NAME_RE = re.compile(r"^#[A-Za-z_][A-Za-z0-9_]*$")
PLACEHOLDER_RE = re.compile(r"\{([^{}]+)\}")
SELECT_RE = re.compile(r"^\s*(select|with|\()", re.IGNORECASE | re.DOTALL)
CONTROL_OR_SPACE_RE = re.compile(r"[\x00-\x20<>\"{}|\\^`]")

EXCLUDED_MODES = {"Sh", "No", "NN"}


@dataclass
class MappingRow:
    source_line: int
    mode: str
    subject: str
    predicate: str
    object: str
    datatype: str
    language: str
    table_spec: str
    notes: str = ""


@dataclass
class GeneratedStatement:
    row: MappingRow
    select_sql: Optional[str]
    insert_sql: Optional[str]
    skipped: bool
    warnings: List[str] = field(default_factory=list)
    validate_bare_object_uri: bool = False
    triples_produced: int = 0
    error_triples: int = 0
    execution_error: str = ""


@dataclass
class DefinitionResult:
    row: MappingRow
    variable_name: str = ""
    value: str = ""
    skipped: bool = False
    warnings: List[str] = field(default_factory=list)
    execution_error: str = ""


@dataclass
class RunStats:
    schema_name: str
    generated: int = 0
    skipped: int = 0
    warnings: int = 0
    statements_executed: int = 0
    statements_failed: int = 0
    triples: int = 0
    error_triples: int = 0


def quote_ident(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def qualified_name_sql(name: str) -> str:
    name = name.strip()
    if not name:
        raise ValueError("Table name must not be empty")
    if '"' in name:
        return name
    parts = name.split(".")
    if not all(IDENT_RE.match(p) for p in parts):
        raise ValueError(f"Unsafe SQL identifier: {name!r}")
    return ".".join(quote_ident(p) for p in parts)


def sql_quote_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def read_mapping(path: Path) -> List[MappingRow]:
    rows: List[MappingRow] = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []
        mode_col = "Mode" if "Mode" in fieldnames else "Hold" if "Hold" in fieldnames else None
        required = {"Subject", "Predicate", "Object", "DataType", "Language", "Table"}
        missing = required.difference(fieldnames)
        if missing:
            raise ValueError(f"Mapping CSV is missing columns: {', '.join(sorted(missing))}")
        if mode_col is None:
            raise ValueError("Mapping CSV must contain a Mode column. Old Hold column is still accepted.")

        for source_line, r in enumerate(reader, start=2):
            mode = (r.get(mode_col) or "").strip()
            subject = (r.get("Subject") or "").strip()
            predicate = (r.get("Predicate") or "").strip()
            obj = (r.get("Object") or "").strip()
            datatype = (r.get("DataType") or "").strip()
            language = (r.get("Language") or "").strip()
            table_spec = (r.get("Table") or "").strip()
            notes = (r.get("Notes") or "").strip()

            if not any([mode, subject, predicate, obj, datatype, language, table_spec]):
                continue

            if mode.lower() in {excluded_mode.lower() for excluded_mode in EXCLUDED_MODES}:
                continue

            # Old Hold semantics: non-empty Hold values other than Def skip rows.
            if mode_col == "Hold" and mode and mode.lower() != "def":
                continue

            if mode.lower() == "def":
                # Def rows are intentionally not validated as triple mappings.
                # Predicate and Object are not required. Subject is optional too:
                # if missing, the variable name will be derived from the Def query output column.
                if not table_spec:
                    raise ValueError(f"CSV line {source_line}: Mode=Def requires a Table data source")
            else:
                if not subject or not predicate or not obj:
                    # Incomplete non-Def rows are ignored instead of aborting the run.
                    # This allows separator/comment-style rows in the mapping file.
                    continue

            rows.append(MappingRow(source_line, mode, subject, predicate, obj, datatype, language, table_spec, notes))
    return rows


def read_schema_names_csv(path: Path, schema_column: Optional[str]) -> List[str]:
    names: List[str] = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
        f.seek(0)
        has_header = csv.Sniffer().has_header(sample) if sample.strip() else False
        if has_header:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                return []
            col = schema_column or reader.fieldnames[0]
            if col not in reader.fieldnames:
                raise ValueError(f"Schema column {col!r} not found. CSV columns: {reader.fieldnames}")
            for row in reader:
                value = (row.get(col) or "").strip()
                if value:
                    names.append(value)
        else:
            reader2 = csv.reader(f)
            for row in reader2:
                if row and row[0].strip():
                    names.append(row[0].strip())
    seen = set()
    out = []
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def connect(args):
    password = None
    if args.password_stdin:
        password = getpass.getpass("PostgreSQL password: ")
    kwargs = {
        "dbname": args.dbname,
        "user": args.user,
        "host": args.host,
        "port": args.port,
    }
    if password:
        kwargs["password"] = password
    if psycopg is not None:
        return psycopg.connect(**kwargs)
    if psycopg2 is not None:
        return psycopg2.connect(**kwargs)
    raise RuntimeError("Install either psycopg or psycopg2-binary, e.g. pip install psycopg2-binary")


def db_fetchall(cur) -> List[Tuple]:
    return list(cur.fetchall())


def load_schema_columns(conn, schema_name: str) -> Dict[str, Set[str]]:
    sql = """
        select table_name, column_name
        from information_schema.columns
        where table_schema = %s
        order by table_name, ordinal_position
    """
    with conn.cursor() as cur:
        cur.execute(sql, (schema_name,))
        rows = db_fetchall(cur)
    tables: Dict[str, Set[str]] = {}
    for table_name, column_name in rows:
        tables.setdefault(str(table_name), set()).add(str(column_name))
    return tables


def ensure_target_table(conn, target_table: str) -> None:
    target = qualified_name_sql(target_table)
    sql = f"""
    create table if not exists {target} (
        subject text not null,
        predicate text not null,
        object text not null,
        schema_name text not null
    )
    """
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()


def truncate_target_table(conn, target_table: str, schema_name: Optional[str] = None) -> None:
    target = qualified_name_sql(target_table)
    with conn.cursor() as cur:
        if schema_name:
            cur.execute(f"delete from {target} where schema_name = %s", (schema_name,))
        else:
            cur.execute(f"truncate table {target}")
    conn.commit()


def expand_prefixed_text(text: str, *, for_datatype: bool = False) -> str:
    if for_datatype and text in BARE_XSD_TYPES:
        return PREFIXES["xsd"] + text
    m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*|):(.*)$", text, re.S)
    if not m:
        return text
    prefix_raw, rest = m.group(1), m.group(2)
    prefix = "" if prefix_raw == ":" else prefix_raw
    if prefix not in PREFIXES:
        return text
    return PREFIXES[prefix] + rest


def resolve_global_placeholders(pattern: str, variables: Dict[str, str]) -> Tuple[str, List[str]]:
    warnings: List[str] = []

    def repl(m: re.Match) -> str:
        name = m.group(1).strip()
        if not name.startswith("#"):
            return m.group(0)
        if name not in variables:
            warnings.append(f"undefined global variable {name}")
            return ""
        return variables[name]

    return PLACEHOLDER_RE.sub(repl, pattern), warnings


def apply_variables_to_row(row: MappingRow, variables: Dict[str, str]) -> Tuple[MappingRow, List[str]]:
    warnings: List[str] = []
    fields = []
    for value in [row.subject, row.predicate, row.object, row.datatype, row.language, row.table_spec]:
        new_value, w = resolve_global_placeholders(value, variables)
        warnings.extend(w)
        fields.append(new_value)
    return MappingRow(
        source_line=row.source_line,
        mode=row.mode,
        subject=fields[0],
        predicate=fields[1],
        object=fields[2],
        datatype=fields[3],
        language=fields[4],
        table_spec=fields[5],
        notes=row.notes,
    ), warnings


def sql_text_expr_from_pattern(pattern: str, *, expand_prefixes: bool) -> Tuple[str, List[str]]:
    parts: List[str] = []
    placeholders: List[str] = []
    pos = 0
    for m in PLACEHOLDER_RE.finditer(pattern):
        fixed = pattern[pos:m.start()]
        if fixed:
            if expand_prefixes:
                fixed = expand_prefixed_text(fixed)
            parts.append(sql_quote_literal(fixed))
        expr = m.group(1).strip()
        placeholders.append(expr)
        parts.append(f"({expr})::text")
        pos = m.end()
    fixed = pattern[pos:]
    if fixed:
        if expand_prefixes:
            fixed = expand_prefixed_text(fixed)
        parts.append(sql_quote_literal(fixed))
    if not parts:
        return "''", placeholders
    return " || ".join(parts), placeholders


def uri_body_expr(pattern: str) -> Tuple[str, List[str]]:
    return sql_text_expr_from_pattern(pattern, expand_prefixes=True)


def uri_term_expr(pattern: str) -> Tuple[str, List[str]]:
    body_expr, placeholders = uri_body_expr(pattern)
    return f"'<' || ({body_expr}) || '>'", placeholders


def escaped_literal_expr(value_expr: str) -> str:
    return (
        "replace("
        "replace("
        "replace("
        "replace((" + value_expr + ")::text, chr(92), chr(92) || chr(92)), "
        "chr(10), chr(92) || 'n'), "
        "chr(13), chr(92) || 'r'), "
        "'\"', chr(92) || '\"')"
    )


def datatype_uri_expr(datatype_pattern: str) -> Tuple[Optional[str], List[str]]:
    if not datatype_pattern:
        return None, []
    if PLACEHOLDER_RE.search(datatype_pattern):
        expr, placeholders = sql_text_expr_from_pattern(datatype_pattern, expand_prefixes=True)
        return expr, placeholders
    return sql_quote_literal(expand_prefixed_text(datatype_pattern, for_datatype=True)), []


def language_expr(language_pattern: str) -> Tuple[Optional[str], List[str]]:
    if not language_pattern:
        return None, []
    expr, placeholders = sql_text_expr_from_pattern(language_pattern, expand_prefixes=False)
    return expr, placeholders


def object_term_expr(pattern: str, datatype: str, language: str) -> Tuple[str, List[str], Optional[str], bool]:
    placeholders: List[str] = []
    if datatype or language:
        value_expr, ph = sql_text_expr_from_pattern(pattern, expand_prefixes=False)
        placeholders.extend(ph)
        escaped = escaped_literal_expr(value_expr)
        term = "'\"' || " + escaped + " || '\"'"
        dt_expr, dt_ph = datatype_uri_expr(datatype)
        lang_expr, lang_ph = language_expr(language)
        placeholders.extend(dt_ph)
        placeholders.extend(lang_ph)
        if lang_expr is not None:
            term = f"({term} || '@' || ({lang_expr})::text)"
        if dt_expr is not None:
            term = f"({term} || '^^<' || ({dt_expr})::text || '>')"
        return term, placeholders, None, False

    body_expr, ph = uri_body_expr(pattern)
    placeholders.extend(ph)
    term = f"'<' || ({body_expr}) || '>'"
    bare_data_placeholder = False
    m = re.fullmatch(r"\{\s*([^{}]+?)\s*\}", pattern)
    if m and not m.group(1).strip().startswith("#"):
        bare_data_placeholder = True
    return term, placeholders, body_expr, bare_data_placeholder


def normalize_table_spec(table_spec: str) -> Tuple[str, List[str]]:
    warnings: List[str] = []
    s = table_spec.strip()
    original = s

    s2 = re.sub(r"(\$\.[A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\b", r"\1 \2", s)
    if s2 != s:
        warnings.append("corrected table alias notation like $.table.alias to $.table alias")
        s = s2

    s2 = re.sub(r"\bcpc\.cp_id\b", "cpc.cp_rel_id", s)
    if s2 != s:
        warnings.append("corrected cpc.cp_id to cpc.cp_rel_id")
        s = s2

    s2 = re.sub(
        r"select\s+c\.\*\s*,\s*pt\.textvalue\s+as\s+service\s+from\s+\$\.properties\s+p",
        "select p.*, pt.textvalue as service from $.properties p",
        s,
        flags=re.I,
    )
    if s2 != s:
        warnings.append("corrected properties alias c.* to p.*")
        s = s2

    s2 = s.replace("sd:endpontUrl", "sd:endpointUrl")
    if s2 != s:
        warnings.append("corrected sd:endpontUrl to sd:endpointUrl")
        s = s2

    if s != original:
        warnings.append(f"normalized table specification: {s}")
    return s, warnings


def replace_schema_marker(sql: str, data_schema: str) -> str:
    quoted_schema = quote_ident(data_schema)
    sql = sql.replace("$.", quoted_schema + ".")
    sql = sql.replace("$", quoted_schema)
    return sql


def source_sql(table_spec: str, data_schema: str) -> str:
    if not table_spec:
        return "(select 1 as _dummy) src"
    replaced = replace_schema_marker(table_spec, data_schema)
    stripped = replaced.lstrip()
    if SELECT_RE.match(stripped):
        return f"({replaced}) src"
    return f"{replaced} src"


def tables_referenced_with_marker(table_spec: str) -> Set[str]:
    return set(re.findall(r"\$\.([A-Za-z_][A-Za-z0-9_]*)\b", table_spec))


def is_direct_single_table(table_spec: str) -> Optional[str]:
    m = re.fullmatch(r"\$\.([A-Za-z_][A-Za-z0-9_]*)", table_spec.strip())
    return m.group(1) if m else None


def first_star_table(table_spec: str) -> Optional[str]:
    m = re.match(r"\s*select\s+\*\s+from\s+\$\.([A-Za-z_][A-Za-z0-9_]*)\b(.*)$", table_spec, re.I | re.S)
    if not m:
        return None
    rest = m.group(2)
    if re.search(r"\bjoin\b|,", rest, re.I):
        return None
    return m.group(1)


def simple_identifier_placeholders(placeholders: Iterable[str]) -> Set[str]:
    return {p for p in placeholders if IDENT_RE.match(p)}


def validate_mapping_row(
    row: MappingRow,
    table_columns: Dict[str, Set[str]],
    placeholders: Sequence[str],
    norm_table_spec: str,
) -> Tuple[bool, List[str]]:
    warnings: List[str] = []

    referenced_tables = tables_referenced_with_marker(norm_table_spec)
    missing_tables = sorted(t for t in referenced_tables if t not in table_columns)
    if missing_tables:
        warnings.append("skipped because table(s) are absent in schema: " + ", ".join(missing_tables))
        return True, warnings

    simple_ph = simple_identifier_placeholders(placeholders)
    candidates: List[str] = []
    direct = is_direct_single_table(norm_table_spec)
    star = first_star_table(norm_table_spec)
    if direct:
        candidates.append(direct)
    if star and star not in candidates:
        candidates.append(star)

    for table in candidates:
        if table not in table_columns:
            continue
        missing_fields = sorted(p for p in simple_ph if p not in table_columns[table])
        if missing_fields:
            warnings.append(f"skipped because field(s) are absent in {table}: " + ", ".join(missing_fields))
            return True, warnings

    if "cp_rels" in referenced_tables:
        missing_later = sorted(
            p for p in simple_ph.intersection({"distinct_subjects", "distinct_objects"})
            if p not in table_columns.get("cp_rels", set())
        )
        if missing_later:
            warnings.append("skipped because cp_rels lacks later-added field(s): " + ", ".join(missing_later))
            return True, warnings

    return False, warnings


def null_guards(placeholders: Sequence[str]) -> List[str]:
    seen = set()
    guards = []
    for p in placeholders:
        if not p or p.startswith("#"):
            continue
        g = f"({p}) is not null"
        if g not in seen:
            seen.add(g)
            guards.append(g)
    return guards


def evaluate_definition(conn, row: MappingRow, data_schema: str, variables: Dict[str, str]) -> DefinitionResult:
    result = DefinitionResult(row=row)
    row2, var_warnings = apply_variables_to_row(row, variables)
    result.warnings.extend(var_warnings)
    if any(w.startswith("undefined global variable") for w in var_warnings):
        result.skipped = True
        return result

    norm_spec, norm_warnings = normalize_table_spec(row2.table_spec)
    result.warnings.extend(norm_warnings)
    sql = replace_schema_marker(norm_spec, data_schema)

    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            one = cur.fetchone()
            if one is None:
                result.skipped = True
                result.execution_error = "Def query returned no rows"
                return result
            if len(one) < 1:
                result.skipped = True
                result.execution_error = "Def query returned no columns"
                return result
            value = "" if one[0] is None else str(one[0])
            try:
                another = cur.fetchone()
                if another is not None:
                    result.warnings.append("Def query returned more than one row; using first row")
            except Exception:
                pass
            if row2.subject:
                var_name = row2.subject.strip()
            else:
                desc = getattr(cur, "description", None)
                col_name = desc[0][0] if desc and len(desc) > 0 else "value"
                var_name = "#" + str(col_name)
    except Exception as e:
        conn.rollback()
        result.skipped = True
        result.execution_error = str(e)
        return result

    if not var_name.startswith("#"):
        var_name = "#" + var_name
    if not VAR_NAME_RE.match(var_name):
        result.skipped = True
        result.execution_error = f"Invalid variable name {var_name!r}"
        return result

    result.variable_name = var_name
    result.value = value
    variables[var_name] = value
    return result


def generate_statement_for_row(
    original_row: MappingRow,
    data_schema: str,
    target_table: str,
    table_columns: Dict[str, Set[str]],
    variables: Dict[str, str],
) -> GeneratedStatement:
    row, variable_warnings = apply_variables_to_row(original_row, variables)
    warnings: List[str] = list(variable_warnings)
    if any(w.startswith("undefined global variable") for w in variable_warnings):
        return GeneratedStatement(row=original_row, select_sql=None, insert_sql=None, skipped=True, warnings=warnings)

    norm_spec, norm_warnings = normalize_table_spec(row.table_spec)
    warnings.extend(norm_warnings)

    predicate = row.predicate.replace("sd:endpontUrl", "sd:endpointUrl")
    if predicate != row.predicate:
        warnings.append("corrected predicate sd:endpontUrl to sd:endpointUrl")

    subj_expr, subj_ph = uri_term_expr(row.subject)
    pred_expr, pred_ph = uri_term_expr(predicate)
    obj_expr, obj_ph, raw_object_uri_expr, validate_bare_object_uri = object_term_expr(row.object, row.datatype, row.language)
    placeholders = subj_ph + pred_ph + obj_ph

    skipped, validation_warnings = validate_mapping_row(row, table_columns, placeholders, norm_spec)
    warnings.extend(validation_warnings)
    if skipped:
        return GeneratedStatement(row=original_row, select_sql=None, insert_sql=None, skipped=True, warnings=warnings)

    src = source_sql(norm_spec, data_schema)
    guards = null_guards(placeholders)
    where_clause = ""
    if guards:
        where_clause = " where " + " and ".join(guards)

    schema_literal = sql_quote_literal(data_schema)
    if validate_bare_object_uri and raw_object_uri_expr:
        validation_expr = f"({raw_object_uri_expr})::text"
    else:
        validation_expr = "NULL::text"

    select_sql = (
        "select "
        f"{subj_expr} as subject, "
        f"{pred_expr} as predicate, "
        f"{obj_expr} as object, "
        f"{schema_literal}::text as schema_name, "
        f"{validation_expr} as object_uri_value "
        f"from {src}"
        f"{where_clause}"
    )
    target = qualified_name_sql(target_table)
    insert_select = (
        "select subject, predicate, object, schema_name from ("
        + select_sql
        + ") q"
    )
    insert_sql = f"insert into {target} (subject, predicate, object, schema_name) {insert_select}"
    return GeneratedStatement(
        row=original_row,
        select_sql=select_sql,
        insert_sql=insert_sql,
        skipped=False,
        warnings=warnings,
        validate_bare_object_uri=validate_bare_object_uri,
    )


def generate_statements(
    rows: Sequence[MappingRow],
    data_schema: str,
    target_table: str,
    table_columns: Dict[str, Set[str]],
    variables: Dict[str, str],
) -> List[GeneratedStatement]:
    statements: List[GeneratedStatement] = []
    for r in rows:
        if r.mode.lower() == "def":
            continue
        statements.append(generate_statement_for_row(r, data_schema, target_table, table_columns, variables))
    return statements


def n3_escape_line(subject: str, predicate: str, obj: str) -> str:
    return f"{subject} {predicate} {obj} .\n"


def is_valid_absolute_uri(value: str) -> bool:
    if value is None:
        return False
    if value == "":
        return False
    if CONTROL_OR_SPACE_RE.search(value):
        return False
    parsed = urlparse(value)
    if not parsed.scheme:
        return False
    # RDF IRI schemes like urn: do not require netloc. For http(s), require host.
    if parsed.scheme.lower() in {"http", "https"} and not parsed.netloc:
        return False
    return True


def execute_schema_to_n3(conn, statements: Sequence[GeneratedStatement], out_path: Path, schema_name: str, commit_every: int = 0) -> RunStats:
    stats = RunStats(schema_name=schema_name)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    errors_path = out_path.with_name(out_path.stem + ".errors" + out_path.suffix)
    wrote_errors = False

    with out_path.open("w", encoding="utf-8", newline="") as f, errors_path.open("w", encoding="utf-8", newline="") as ef:
        for item in statements:
            if item.skipped:
                stats.skipped += 1
                stats.warnings += len(item.warnings)
                continue
            stats.generated += 1
            stats.warnings += len(item.warnings)
            try:
                with conn.cursor() as cur:
                    cur.execute(item.select_sql)  # type: ignore[arg-type]
                    while True:
                        rows = cur.fetchmany(5000)
                        if not rows:
                            break
                        for row in rows:
                            subject, predicate, obj, _schema_name, object_uri_value = row
                            if item.validate_bare_object_uri and not is_valid_absolute_uri(str(object_uri_value)):
                                ef.write(n3_escape_line(str(subject), str(predicate), str(obj)))
                                item.error_triples += 1
                                stats.error_triples += 1
                                wrote_errors = True
                            else:
                                f.write(n3_escape_line(str(subject), str(predicate), str(obj)))
                                item.triples_produced += 1
                                stats.triples += 1
                stats.statements_executed += 1
            except Exception as e:
                conn.rollback()
                item.execution_error = str(e)
                stats.statements_failed += 1
                print(f"ERROR [{schema_name}] mapping line {item.row.source_line}: {e}", file=sys.stderr)
            else:
                if commit_every and stats.statements_executed % commit_every == 0:
                    conn.commit()
        conn.commit()

    if not wrote_errors:
        try:
            errors_path.unlink()
        except FileNotFoundError:
            pass
    return stats


def execute_schema_to_table(conn, statements: Sequence[GeneratedStatement], schema_name: str, commit_every: int = 25) -> RunStats:
    stats = RunStats(schema_name=schema_name)
    for item in statements:
        if item.skipped:
            stats.skipped += 1
            stats.warnings += len(item.warnings)
            continue
        stats.generated += 1
        stats.warnings += len(item.warnings)
        try:
            with conn.cursor() as cur:
                cur.execute(item.insert_sql)  # type: ignore[arg-type]
                rowcount = cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0
                item.triples_produced = rowcount
                stats.triples += rowcount
            stats.statements_executed += 1
            if commit_every and stats.statements_executed % commit_every == 0:
                conn.commit()
        except Exception as e:
            conn.rollback()
            item.execution_error = str(e)
            stats.statements_failed += 1
            print(f"ERROR [{schema_name}] mapping line {item.row.source_line}: {e}", file=sys.stderr)
    conn.commit()
    return stats


def safe_filename_part(text: str, limit: int = 120) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_")
    return (text or "schema")[:limit]


def write_manifest(path: Path, schema_name: str, definitions: Sequence[DefinitionResult], statements: Sequence[GeneratedStatement]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "schema_name", "mapping_line", "mode", "skipped", "triples_produced", "error_triples",
            "execution_error", "warnings", "variable", "value", "subject", "predicate", "object",
            "datatype", "language", "table"
        ])
        for d in definitions:
            writer.writerow([
                schema_name,
                d.row.source_line,
                "Def",
                "yes" if d.skipped else "no",
                "",
                "",
                d.execution_error,
                "; ".join(d.warnings),
                d.variable_name,
                d.value,
                d.row.subject,
                d.row.predicate,
                d.row.object,
                d.row.datatype,
                d.row.language,
                d.row.table_spec,
            ])
        for item in statements:
            writer.writerow([
                schema_name,
                item.row.source_line,
                item.row.mode,
                "yes" if item.skipped else "no",
                item.triples_produced,
                item.error_triples,
                item.execution_error,
                "; ".join(item.warnings),
                "",
                "",
                item.row.subject,
                item.row.predicate,
                item.row.object,
                item.row.datatype,
                item.row.language,
                item.row.table_spec,
            ])


def save_sql(path: Path, statements: Sequence[GeneratedStatement], mode: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for item in statements:
            if item.skipped:
                continue
            sql = item.insert_sql if mode == "table" else item.select_sql
            if sql:
                one_line = " ".join(sql.split())
                f.write(one_line + ";\n")


def print_stats(stats: RunStats) -> None:
    print(
        f"{stats.schema_name}: generated={stats.generated}, skipped={stats.skipped}, "
        f"executed={stats.statements_executed}, failed={stats.statements_failed}, "
        f"triples={stats.triples}, error_triples={stats.error_triples}, warnings={stats.warnings}"
    )


def process_schema(conn, args, mapping_rows: Sequence[MappingRow], schema_name: str) -> Tuple[RunStats, List[DefinitionResult], List[GeneratedStatement]]:
    table_columns = load_schema_columns(conn, schema_name)
    if not table_columns:
        print(f"WARNING [{schema_name}]: no tables/columns found in information_schema; skipping", file=sys.stderr)
        return RunStats(schema_name=schema_name), [], []

    variables: Dict[str, str] = {}
    definitions: List[DefinitionResult] = []
    for row in mapping_rows:
        if row.mode.lower() == "def":
            d = evaluate_definition(conn, row, schema_name, variables)
            definitions.append(d)
            if d.execution_error:
                print(f"WARNING [{schema_name}] Def line {row.source_line}: {d.execution_error}", file=sys.stderr)

    statements = generate_statements(mapping_rows, schema_name, args.target_table, table_columns, variables)

    if args.delete_schema_before_insert and args.mode == "table":
        truncate_target_table(conn, args.target_table, schema_name=schema_name)

    if args.save_sql:
        if args.out_dir:
            sql_path = args.out_dir / f"{safe_filename_part(schema_name)}_{args.mode}.sql"
        elif args.out_n3:
            sql_path = args.out_n3.with_suffix(".sql")
        else:
            sql_path = Path(f"{safe_filename_part(schema_name)}_{args.mode}.sql")
        save_sql(sql_path, statements, args.mode)

    if args.mode == "n3":
        out_path = args.out_n3 if args.schema else args.out_dir / f"{safe_filename_part(schema_name)}.n3"  # type: ignore[operator]
        stats = execute_schema_to_n3(conn, statements, out_path, schema_name, commit_every=args.commit_every)
    else:
        stats = execute_schema_to_table(conn, statements, schema_name, commit_every=args.commit_every)

    # Add definition warnings to stats after triple execution.
    stats.warnings += sum(len(d.warnings) for d in definitions)
    stats.skipped += sum(1 for d in definitions if d.skipped)
    stats.statements_failed += sum(1 for d in definitions if d.execution_error)
    return stats, definitions, statements


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate and execute RDF triple SQL directly from PostgreSQL schema metadata.")
    parser.add_argument("--mapping", required=True, type=Path, help="Path to mapping CSV file")

    schema_group = parser.add_mutually_exclusive_group(required=True)
    schema_group.add_argument("--schema", help="Single PostgreSQL data schema name")
    schema_group.add_argument("--schemas-csv", type=Path, help="CSV file containing schema names")
    parser.add_argument("--schema-column", help="Column name in --schemas-csv. Defaults to first column.")

    parser.add_argument("--mode", choices=["n3", "table"], required=True, help="Output mode")
    parser.add_argument("--out-n3", type=Path, help="Output .n3 file for single-schema --mode n3")
    parser.add_argument("--out-dir", type=Path, help="Output directory for batch --mode n3, manifests, and optional SQL")
    parser.add_argument("--target-table", default="public.rdf_triples", help="Target table for --mode table")
    parser.add_argument("--create-target-table", action="store_true", help="Create target table if missing; includes schema_name 4th column")
    parser.add_argument("--truncate-target-table", action="store_true", help="Truncate target table before processing all schemas")
    parser.add_argument("--delete-schema-before-insert", action="store_true", help="Delete existing rows for each schema_name before inserting")
    parser.add_argument("--save-sql", action="store_true", help="Also save generated SQL statements")
    parser.add_argument("--manifest", type=Path, help="Manifest CSV path for single schema. Batch mode writes one manifest per schema to --out-dir.")

    parser.add_argument("--dbname", required=True)
    parser.add_argument("--user", required=True)
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=5432)
    parser.add_argument("--password-stdin", action="store_true")
    parser.add_argument("--commit-every", type=int, default=25)

    args = parser.parse_args()

    if not args.mapping.exists():
        raise FileNotFoundError(args.mapping)
    if args.mode == "n3" and args.schema and not args.out_n3:
        raise ValueError("For single-schema --mode n3, provide --out-n3")
    if args.mode == "n3" and args.schemas_csv and not args.out_dir:
        raise ValueError("For batch --mode n3, provide --out-dir")
    if args.schemas_csv and not args.schemas_csv.exists():
        raise FileNotFoundError(args.schemas_csv)

    mapping_rows = read_mapping(args.mapping)
    schema_names = [args.schema] if args.schema else read_schema_names_csv(args.schemas_csv, args.schema_column)  # type: ignore[arg-type]
    if not schema_names:
        raise ValueError("No schema names found")

    conn = connect(args)
    try:
        if args.mode == "table" and args.create_target_table:
            ensure_target_table(conn, args.target_table)
        if args.mode == "table" and args.truncate_target_table:
            truncate_target_table(conn, args.target_table)

        all_stats: List[RunStats] = []
        for schema_name in schema_names:
            stats, definitions, statements = process_schema(conn, args, mapping_rows, schema_name)

            if args.manifest and len(schema_names) == 1:
                write_manifest(args.manifest, schema_name, definitions, statements)
            elif args.out_dir:
                write_manifest(args.out_dir / f"{safe_filename_part(schema_name)}_manifest.csv", schema_name, definitions, statements)

            all_stats.append(stats)
            print_stats(stats)

        total = RunStats(schema_name="TOTAL")
        for s in all_stats:
            total.generated += s.generated
            total.skipped += s.skipped
            total.warnings += s.warnings
            total.statements_executed += s.statements_executed
            total.statements_failed += s.statements_failed
            total.triples += s.triples
            total.error_triples += s.error_triples
        print_stats(total)
        return 1 if total.statements_failed else 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
