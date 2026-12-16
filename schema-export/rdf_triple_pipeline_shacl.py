"""Run rdf_triple_pipeline with SHACL prefixes and blank-node templates.

Use the same arguments as rdf_triple_pipeline.py, with --mapping mapping_shacl.csv.
A subject or untyped object beginning with _: denotes a blank node. Identical
expanded labels denote the same node within a schema. Labels are encoded as
UTF-8 hex to make all substitutions safe in both N-Triples and table output.
"""

from contextlib import contextmanager
from unittest.mock import patch

if __package__:
    from . import rdf_triple_pipeline as pipeline
else:
    import rdf_triple_pipeline as pipeline


def blank_term(pattern):
    body, fields = pipeline.sql_text_expr_from_pattern(pattern[2:], expand_prefixes=False)
    return f"'_:b' || encode(convert_to(({body})::text, 'UTF8'), 'hex')", fields


@contextmanager
def shacl_support():
    """Only extend term generation for this run, including saved/INSERT SQL."""
    uri_term = pipeline.uri_term_expr
    object_term = pipeline.object_term_expr

    def resource(pattern):
        if pattern.startswith("_:"):
            return blank_term(pattern)
        return uri_term(pattern)

    def obj(pattern, datatype, language):
        if pattern.startswith("_:") and not datatype and not language:
            term, fields = blank_term(pattern)
            return term, fields, None, False
        return object_term(pattern, datatype, language)

    with (
        patch.dict(pipeline.PREFIXES, sh="http://www.w3.org/ns/shacl#"),
        patch.object(pipeline, "uri_term_expr", resource),
        patch.object(pipeline, "object_term_expr", obj),
    ):
        yield


if __name__ == "__main__":
    with shacl_support():
        raise SystemExit(pipeline.main())
