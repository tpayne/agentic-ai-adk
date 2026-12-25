"""NIST CSF 2.0 Executive Word (.docx) Document Builder Wrapper."""

from __future__ import annotations

from typing import Any, Dict, Optional
import docx

from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC


def build_nist_csf_document(
    doc: docx.Document,
    data: Dict[str, Any],
    process_name: str,
    output_path: Optional[str] = None,
) -> str:
    # Imported here because that module uses helpers from this package.
    from process_toolkit.cyber_maturity.docgen_sections import build_cyber_document

    return build_cyber_document(NIST_CSF_SPEC, doc, data, process_name, output_path=output_path)
