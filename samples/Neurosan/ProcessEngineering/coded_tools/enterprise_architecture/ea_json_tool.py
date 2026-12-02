import asyncio
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from process_interface.schema.ea_json import (
    load_master_ea_json,
    load_ea_template,
    load_full_ea_context,
    persist_final_ea_json,
    validate_ea_json,
)


class LoadMasterEAJsonCodedTool(CodedTool):
    """Loads the existing Enterprise Architecture JSON baseline, or the empty template if
    none exists yet. ALWAYS returns a valid object -- never None."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_master_ea_json()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class LoadEATemplateCodedTool(CodedTool):
    """Loads the empty Enterprise Architecture JSON template, for completeness checks."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_ea_template()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class LoadFullEAContextCodedTool(CodedTool):
    """Loads the existing Enterprise Architecture JSON baseline, pinned to the Enterprise Architecture schema
    (not auto-detected), for the scenario-tester agent."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return load_full_ea_context()

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class ValidateEAJsonCodedTool(CodedTool):
    """Validates a Enterprise Architecture JSON object against the minimal structural rules
    (document_metadata required fields, requirement id/acceptance-criteria
    cross-field check)."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return validate_ea_json(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)


class PersistFinalEAJsonCodedTool(CodedTool):
    """Validates and writes the final Enterprise Architecture JSON to output/ea_data.json.

    NOTE: this is called mid-loop (by EA_Architect_Agent, on any iteration where
    it actually changed something) -- NOT only once at the true end of a
    run -- so it must NOT release the pipeline lock here; see
    doc_generation_tool.py's GenerateEADocumentCodedTool, which is this
    pipeline's actual last step, for where that happens instead."""

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return persist_final_ea_json(args.get("json_content"))

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return await asyncio.to_thread(self.invoke, args, sly_data)
