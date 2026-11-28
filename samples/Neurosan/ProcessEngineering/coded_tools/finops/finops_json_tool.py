import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.schema.finops_json import (
    diagnose_finops_missing_fields,
    load_finops_template,
    load_full_finops_context,
    load_master_finops_json,
    persist_final_finops_json,
    validate_finops_json,
)


class LoadMasterFinopsJsonCodedTool(CodedTool):
    """Loads the existing FinOps assessment JSON baseline, or the
    empty template if none exists yet. ALWAYS returns a valid object --
    never None."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_master_finops_json()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class LoadFullFinopsContextCodedTool(CodedTool):
    """Same content as LoadMasterFinopsJsonCodedTool -- kept as a separate
    class for consultant/reviewer agents, mirroring process_interface's
    own load_full_finops_context name."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_full_finops_context()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class LoadFinopsTemplateCodedTool(CodedTool):
    """Loads the empty FinOps assessment JSON schema template, for
    completeness checks."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_finops_template()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ValidateFinopsJsonCodedTool(CodedTool):
    """Validates a FinOps assessment JSON object against the required
    structural rules."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return validate_finops_json(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class PersistFinalFinopsJsonCodedTool(CodedTool):
    """Validates and writes the final FinOps assessment JSON to
    output/finops_data.json."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return persist_final_finops_json(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class DiagnoseFinopsMissingFieldsCodedTool(CodedTool):
    """Diagnoses missing or incomplete domains and fields in a FinOps
    assessment JSON object and returns target interview questions to ask."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return diagnose_finops_missing_fields(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
