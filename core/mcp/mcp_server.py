"""
MCP Server Implementation

Implements a Model Context Protocol server that can expose resources,
tools, and prompts to LLM applications.
"""

import uuid
import inspect
import hashlib
import json
import time
from typing import Dict, List, Optional, Any, Callable
import logging

from backend.observability.context import (
    bound_trace_span,
    current_parent_span_id,
    current_span_id,
    current_trace_id,
    parse_traceparent,
)
from core.mcp.connector_metrics import infer_connector_id, record_connector_execution
from core.mcp.contract_validation import (
    ContractValidationError,
    validate_tool_arguments,
    validate_tool_result,
)
from core.mcp.scope_enforcement import enforce_scopes, parse_execution_context
from .mcp_protocol import (
    MCPResource,
    MCPTool,
    MCPPrompt,
    MCPServerInfo,
    MCPCapabilities,
    MCPMethod,
    MCPRequestHandler,
    MCPError,
    MCPErrorCode,
    MCPMessage,
)


logger = logging.getLogger(__name__)


class MCPServer(MCPRequestHandler):
    """
    MCP Server implementation for DataLogicEngine

    Exposes knowledge graph resources, tools, and prompts via MCP protocol
    """

    def __init__(
        self,
        name: str,
        version: str = "1.0.0",
        description: Optional[str] = None,
        resource_update_notifier: Optional[Callable[[str, Dict[str, Any]], Any]] = None,
    ):
        super().__init__()
        self.name = name
        self.version = version
        self.description = description or f"DataLogicEngine MCP Server: {name}"
        self.resource_update_notifier = resource_update_notifier

        # Server state
        self.server_id = str(uuid.uuid4())
        self.initialized = False
        self.client_info = None
        self.client_callback: Optional[Callable] = None

        # Resource, tool, and prompt registries
        self.resources: Dict[str, MCPResource] = {}
        self.resource_handlers: Dict[str, Callable] = {}
        self.tools: Dict[str, MCPTool] = {}
        self.tool_handlers: Dict[str, Callable] = {}
        self.prompts: Dict[str, MCPPrompt] = {}
        self.prompt_handlers: Dict[str, Callable] = {}

        # Subscriptions
        self.resource_subscriptions: Dict[str, List[str]] = {}

        # Initialize capabilities
        self.capabilities = MCPCapabilities(
            resources=True,
            tools=True,
            prompts=True,
            logging=True,
            experimental={
                "ukg_integration": True,
                "simulation_engine": True,
                "knowledge_algorithms": True,
            },
        )

        # Register standard handlers
        self._register_standard_handlers()

    def _register_standard_handlers(self):
        """Register standard MCP method handlers"""
        self.register_handler(MCPMethod.INITIALIZE.value, self._handle_initialize)
        self.register_handler(
            MCPMethod.RESOURCES_LIST.value, self._handle_resources_list
        )
        self.register_handler(
            MCPMethod.RESOURCES_READ.value, self._handle_resources_read
        )
        self.register_handler(
            MCPMethod.RESOURCES_SUBSCRIBE.value, self._handle_resources_subscribe
        )
        self.register_handler(
            MCPMethod.RESOURCES_UNSUBSCRIBE.value, self._handle_resources_unsubscribe
        )
        self.register_handler(MCPMethod.TOOLS_LIST.value, self._handle_tools_list)
        self.register_handler(MCPMethod.TOOLS_CALL.value, self._handle_tools_call)
        self.register_handler(MCPMethod.PROMPTS_LIST.value, self._handle_prompts_list)
        self.register_handler(MCPMethod.PROMPTS_GET.value, self._handle_prompts_get)

    def register_client_callback(self, callback: Callable):
        """Register a callback to send requests/notifications to the client"""
        self.client_callback = callback

    async def sample_completions(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Request model completions from the connected client (sampling)"""
        if not self.client_callback:
            raise MCPError(
                MCPErrorCode.INTERNAL_ERROR,
                "No client callback registered for sampling",
            )

        message = MCPMessage(
            method=MCPMethod.SAMPLING_CREATE_MESSAGE.value, params=params
        )
        response = await self.client_callback(message)
        if response.error:
            raise MCPError(
                response.error.get("code", MCPErrorCode.INTERNAL_ERROR),
                response.error.get("message", "Sampling failed"),
            )
        return response.result

    async def _handle_initialize(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Handle initialization request"""
        if not isinstance(params, dict):
            raise MCPError(MCPErrorCode.INVALID_PARAMS, "Invalid initialize parameters")
        server_info = MCPServerInfo(
            name=self.name, version=self.version, capabilities=self.capabilities
        )
        requested_version = params.get("protocolVersion")
        if requested_version != server_info.protocol_version:
            raise MCPError(
                MCPErrorCode.INVALID_PARAMS,
                f"Unsupported MCP protocol version: {requested_version!r}; "
                f"expected {server_info.protocol_version!r}",
                data={
                    "reason": "MCP_PROTOCOL_UNSUPPORTED",
                    "received": requested_version,
                    "expected": server_info.protocol_version,
                },
            )

        self.client_info = params.get("clientInfo")
        self.initialized = True

        logger.info(
            f"MCP Server '{self.name}' initialized with client: {self.client_info}"
        )

        return {
            "protocolVersion": server_info.protocol_version,
            "capabilities": {
                "resources": {"subscribe": True}
                if self.capabilities.resources
                else None,
                "tools": {} if self.capabilities.tools else None,
                "prompts": {} if self.capabilities.prompts else None,
                "logging": {} if self.capabilities.logging else None,
                "experimental": self.capabilities.experimental,
            },
            "serverInfo": {"name": server_info.name, "version": server_info.version},
        }

    async def _handle_resources_list(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Handle resources list request"""
        resources = [
            {
                "uri": resource.uri,
                "name": resource.name,
                "description": resource.description,
                "mimeType": resource.mime_type,
                "metadata": resource.metadata,
            }
            for resource in self.resources.values()
        ]

        return {"resources": resources}

    async def _handle_resources_read(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Handle resource read request"""
        uri = params.get("uri")
        if not uri:
            raise MCPError(MCPErrorCode.INVALID_PARAMS, "Missing 'uri' parameter")

        if uri not in self.resource_handlers:
            raise MCPError(
                MCPErrorCode.RESOURCE_NOT_FOUND, f"Resource not found: {uri}"
            )

        handler = self.resource_handlers[uri]
        content = await handler(params)

        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": self.resources[uri].mime_type or "text/plain",
                    "text": content if isinstance(content, str) else str(content),
                }
            ]
        }

    async def _handle_resources_subscribe(
        self, params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Handle resource subscription request"""
        uri = params.get("uri")
        if not uri:
            raise MCPError(MCPErrorCode.INVALID_PARAMS, "Missing 'uri' parameter")

        if uri not in self.resources:
            raise MCPError(
                MCPErrorCode.RESOURCE_NOT_FOUND, f"Resource not found: {uri}"
            )

        # Track subscription
        if uri not in self.resource_subscriptions:
            self.resource_subscriptions[uri] = []

        logger.info(f"Resource subscribed: {uri}")
        return {}

    async def _handle_resources_unsubscribe(
        self, params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Handle resource unsubscription request"""
        uri = params.get("uri")
        if not uri:
            raise MCPError(MCPErrorCode.INVALID_PARAMS, "Missing 'uri' parameter")

        if uri in self.resource_subscriptions:
            del self.resource_subscriptions[uri]

        logger.info(f"Resource unsubscribed: {uri}")
        return {}

    async def _handle_tools_list(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Handle tools list request"""
        tools = [
            {
                "name": tool.name,
                "description": tool.description,
                "inputSchema": tool.input_schema,
                "metadata": tool.metadata,
            }
            for tool in self.tools.values()
        ]

        return {"tools": tools}

    async def handle_request(
        self,
        message: MCPMessage,
        *,
        execution_context: Optional[Dict[str, Any]] = None,
    ) -> MCPMessage:
        """Handle an incoming MCP request with server-owned execution context."""
        if (
            message.method == MCPMethod.TOOLS_CALL.value
            and self.handlers.get(message.method) == self._handle_tools_call
        ):
            try:
                result = await self._handle_tools_call(
                    message.params or {},
                    execution_context=execution_context,
                )
                return MCPMessage(id=message.id, result=result)
            except MCPError as e:
                return MCPMessage(id=message.id, error=e.to_dict())
            except Exception:
                error = MCPError(MCPErrorCode.INTERNAL_ERROR, "Internal MCP error")
                return MCPMessage(id=message.id, error=error.to_dict())
        return await super().handle_request(message)

    async def _handle_tools_call(
        self,
        params: Dict[str, Any],
        *,
        execution_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Handle tool call request"""
        if not isinstance(params, dict):
            raise MCPError(MCPErrorCode.INVALID_PARAMS, "Invalid tool call parameters")
        if "context" in params:
            raise MCPError(
                MCPErrorCode.INVALID_PARAMS,
                "Caller-supplied identity context is not allowed",
                data={"code": "MCP_CALLER_CONTEXT_REJECTED"},
            )
        tool_name = params.get("name")
        arguments = params.get("arguments", {})

        if not tool_name:
            raise MCPError(MCPErrorCode.INVALID_PARAMS, "Missing 'name' parameter")

        if tool_name not in self.tool_handlers:
            raise MCPError(MCPErrorCode.TOOL_NOT_FOUND, f"Tool not found: {tool_name}")

        tool_definition = self.tools[tool_name]
        required_scopes = tool_definition.metadata.get("required_scopes", [])
        parsed_context = parse_execution_context(execution_context)
        enforce_scopes(
            tool_name=tool_name,
            required_scopes=required_scopes,
            context=parsed_context,
            permissive_on_missing_context=False,
        )
        try:
            validate_tool_arguments(tool_name, tool_definition.input_schema, arguments)
        except ContractValidationError as exc:
            raise MCPError(MCPErrorCode.INVALID_PARAMS, str(exc)) from exc

        started = time.perf_counter()
        success = False
        incoming_trace_id = current_trace_id()
        incoming_parent_span_id = current_span_id() or current_parent_span_id()
        if isinstance(execution_context, dict):
            parsed_tp = parse_traceparent(execution_context.get("traceparent"))
            if parsed_tp is not None:
                incoming_trace_id = incoming_trace_id or parsed_tp[0]
                incoming_parent_span_id = incoming_parent_span_id or parsed_tp[1]
            elif execution_context.get("trace_id") and incoming_trace_id is None:
                incoming_trace_id = str(execution_context["trace_id"])
            if (
                execution_context.get("parent_span_id")
                and incoming_parent_span_id is None
            ):
                incoming_parent_span_id = str(execution_context["parent_span_id"])
        with bound_trace_span(
            trace_id=incoming_trace_id,
            parent_span_id=incoming_parent_span_id,
        ):
            try:
                handler = self.tool_handlers[tool_name]
                call_arguments = dict(arguments or {})
                call_arguments["_execution_context"] = parsed_context.to_dict()

                handler_result = handler(call_arguments)
                if inspect.isawaitable(handler_result):
                    result = await handler_result
                else:
                    result = handler_result
                try:
                    validate_tool_result(
                        tool_name, tool_definition.metadata.get("output_schema"), result
                    )
                except ContractValidationError as exc:
                    raise MCPError(MCPErrorCode.TOOL_EXECUTION_ERROR, str(exc)) from exc
                success = True

                receipt = self._audit_tool_call(
                    tool_name, arguments, parsed_context, status="success"
                )
                payload: dict[str, Any] = {
                    "content": [{"type": "text", "text": str(result)}]
                }
                if receipt:
                    payload["_meta"] = {
                        "audit_status": "degraded",
                        "audit_reference": receipt,
                    }
                return payload
            except Exception as e:
                self._audit_tool_call(
                    tool_name,
                    arguments,
                    parsed_context,
                    status="failure",
                    error_code=type(e).__name__,
                )

                logger.error(
                    "Tool execution error (%s): %s", tool_name, type(e).__name__
                )
                raise MCPError(
                    MCPErrorCode.TOOL_EXECUTION_ERROR, "Tool execution failed"
                ) from e
            finally:
                record_connector_execution(
                    tool_name=tool_name,
                    connector_id=infer_connector_id(
                        tool_name,
                        declared_connector=tool_definition.metadata.get("connector"),
                    ),
                    duration_ms=(time.perf_counter() - started) * 1000.0,
                    success=success,
                )

    async def _handle_prompts_list(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Handle prompts list request"""
        prompts = [
            {
                "name": prompt.name,
                "description": prompt.description,
                "arguments": prompt.arguments,
                "metadata": prompt.metadata,
            }
            for prompt in self.prompts.values()
        ]

        return {"prompts": prompts}

    async def _handle_prompts_get(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Handle prompt get request"""
        prompt_name = params.get("name")
        arguments = params.get("arguments", {})

        if not prompt_name:
            raise MCPError(MCPErrorCode.INVALID_PARAMS, "Missing 'name' parameter")

        if prompt_name not in self.prompt_handlers:
            raise MCPError(
                MCPErrorCode.PROMPT_NOT_FOUND, f"Prompt not found: {prompt_name}"
            )

        handler = self.prompt_handlers[prompt_name]
        messages = await handler(arguments)

        return {
            "description": self.prompts[prompt_name].description,
            "messages": messages,
        }

    # Public API for registering resources, tools, and prompts

    def register_resource(
        self,
        uri: str,
        name: str,
        handler: Callable,
        description: Optional[str] = None,
        mime_type: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        """Register a resource with the MCP server"""
        resource = MCPResource(
            uri=uri,
            name=name,
            description=description,
            mime_type=mime_type,
            metadata=metadata or {},
        )
        self.resources[uri] = resource
        self.resource_handlers[uri] = handler
        logger.info(f"Registered resource: {uri}")

    def _audit_tool_call(
        self,
        tool_name: str,
        arguments: Any,
        execution_context: Any,
        *,
        status: str,
        error_code: Optional[str] = None,
    ) -> str | None:
        """Record one MCP tool execution in the enterprise audit log.

        Audit failures are logged but never change the tool result.
        """
        reference = uuid.uuid4().hex
        try:
            details: Dict[str, Any] = {
                "server": self.name,
                "tool": tool_name,
                "arguments_sha256": hashlib.sha256(
                    json.dumps(arguments, sort_keys=True, default=str).encode("utf-8")
                ).hexdigest(),
                "status": status,
            }
            if error_code is not None:
                details["error_code"] = error_code
            trace_id = current_trace_id()
            span_id = current_span_id()
            parent_span_id = current_parent_span_id()
            if trace_id is not None:
                details["trace_id"] = trace_id
            if span_id is not None:
                details["span_id"] = span_id
            if parent_span_id is not None:
                details["parent_span_id"] = parent_span_id
            user_id = getattr(execution_context, "user_id", None)
            from extensions import audit_logger

            event_id = audit_logger.log_audit_event(
                event_type="mcp_tool_execution",
                request_id=reference,
                user_id=str(user_id) if user_id is not None else "system",
                resource_id=tool_name,
                action="TOOL_CALL",
                status=status,
                details=details,
                ip_address="127.0.0.1",
            )
            if getattr(event_id, "degraded", False) is True:
                return str(event_id)
            return None
        except Exception as audit_err:
            logger.error(
                "MCP audit degraded reference=%s outcome=%s error=%s",
                reference,
                status,
                type(audit_err).__name__,
            )
            return reference

    def register_tool(
        self,
        name: str,
        description: str,
        input_schema: Dict[str, Any],
        handler: Callable,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        """Register a tool with the MCP server"""
        tool = MCPTool(
            name=name,
            description=description,
            input_schema=input_schema,
            metadata=metadata or {},
        )
        self.tools[name] = tool
        self.tool_handlers[name] = handler
        logger.info(f"Registered tool: {name}")

    def register_prompt(
        self,
        name: str,
        description: str,
        handler: Callable,
        arguments: Optional[List[Dict[str, Any]]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        """Register a prompt template with the MCP server"""
        prompt = MCPPrompt(
            name=name,
            description=description,
            arguments=arguments or [],
            metadata=metadata or {},
        )
        self.prompts[name] = prompt
        self.prompt_handlers[name] = handler
        logger.info(f"Registered prompt: {name}")

    async def notify_resource_updated(self, uri: str):
        """Notify subscribers that a resource has been updated"""
        if uri in self.resource_subscriptions:
            logger.info(f"Resource updated notification: {uri}")
            # Dynamic notifications support
            if self.client_callback:
                try:
                    notification = MCPMessage(
                        method=MCPMethod.RESOURCES_UPDATED.value, params={"uri": uri}
                    )
                    await self.client_callback(notification)
                except Exception as e:
                    logger.warning(
                        f"Failed to send JSON-RPC update notification for {uri}: {e}"
                    )

        if self.resource_update_notifier:
            try:
                result = self.resource_update_notifier(uri, {"updated": True})
                if inspect.isawaitable(result):
                    await result
            except Exception as e:
                logger.warning(f"Failed to notify resource_update_notifier: {e}")

    def get_server_info(self) -> Dict[str, Any]:
        """Get server information"""
        return {
            "id": self.server_id,
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "initialized": self.initialized,
            "capabilities": {
                "resources": self.capabilities.resources,
                "tools": self.capabilities.tools,
                "prompts": self.capabilities.prompts,
                "logging": self.capabilities.logging,
                "experimental": self.capabilities.experimental,
            },
            "stats": {
                "resources": len(self.resources),
                "tools": len(self.tools),
                "prompts": len(self.prompts),
                "subscriptions": len(self.resource_subscriptions),
            },
        }
