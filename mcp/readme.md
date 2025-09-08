# Hybrid Automated MCP Integration

## Overview

`hybrid_automated.py` is a bridge component that integrates Zoho Analytics MCP (Model Context Protocol) tools with existing LangChain-based data analytics agents. This module enables the AI agent system to perform data modification operations (like adding rows) alongside its existing query and visualization capabilities.

## Architecture

The module serves as an adapter layer between:
- **MCP Server**: Provides Zoho Analytics API tools via Model Context Protocol
- **LangChain Agents**: Handles natural language processing and agent orchestration
- **Zoho Analytics**: Cloud-based business intelligence platform

```
┌─────────────────────┐    ┌──────────────────────┐    ┌─────────────────┐
│   LangChain Agent   │◄──►│  hybrid_automated.py │◄──►│   MCP Server    │
│   (Main System)     │    │   (Bridge/Adapter)   │    │  (analytics.py) │
└─────────────────────┘    └──────────────────────┘    └─────────────────┘
                                        │
                                        ▼
                              ┌─────────────────┐
                              │ Zoho Analytics  │
                              │    Workspace    │
                              └─────────────────┘
```

## Key Components

### MCP Server Configuration
- **Server Name**: `analytics`
- **Transport**: Standard I/O communication
- **Tools**: Exposes `add_row` functionality

### Zoho Analytics Integration
- **Workspace Management**: Connects to specified workspaces and views
- **Data Operations**: Supports row insertion with column mapping

## File Structure

```
mcp/
├── hybrid_automated.py     # Main bridge module
├── analytics.py           # MCP server implementation  
└── AnalyticsClient.py     # Zoho Analytics SDK wrapper
```

## Configuration

### Environment Setup
The module uses a `Config` class with hardcoded credentials (should be moved to environment variables):

```python
class Config:
    CLIENTID = "your_zoho_client_id"
    CLIENTSECRET = "your_zoho_client_secret" 
    REFRESHTOKEN = "your_zoho_refresh_token"
    ORGID = "your_organization_id"
    WORKSPACEID = "your_workspace_id"
    VIEWID = "your_view_id"
```


## Tool Definition

### add_row Tool

**Purpose**: Adds a new row to the connected Zoho Analytics view

**Parameters**:
- `colrowmap` (dict): Dictionary mapping column names to values

**Usage Example**:
```python
# Tool call from LangChain agent
result = add_row({
    "Region": "North America",
    "Product_category": "Electronics", 
    "Product": "Laptop"
})
```

**Return Values**:
- Success: `"row added successfully{result}"`
- Error: `"Error adding row {error_message}"`

## Integration with Main System

### Connection Pattern
```python
# In main LangChain system (langchain_reranker.py)
config = {
    "sql": {
        "command": "python",
        "args": ["analytics.py"],
        "transport": "stdio",            
    }
}

client = MultiServerMCPClient(config)
tools = await client.get_tools()

# Add MCP tools to LangChain agent tools
lang_tools.extend(tools)
```

### Agent Workflow Integration
The MCP tools are seamlessly integrated into the main agent's decision-making process:

1. **Question Classification**: Agent determines if operation requires data modification
2. **Tool Selection**: Chooses appropriate tool (query vs. add_row)
3. **Execution**: Calls MCP tool via LangChain adapter
4. **Response Handling**: Processes results and provides user feedback

## Security Considerations

### Current Issues
- Hardcoded credentials in source code
- No input validation on column values
- Limited error handling

## Usage Examples

### Basic Row Addition
```python
# User asks: "Add a new product entry for MacBook in Electronics category for North America"
# Agent processes and calls:
add_row({
    "Region": "North America",
    "Product_category": "Electronics",
    "Product": "MacBook"
})
```

## Troubleshooting

### Common Issues
1. **Authentication Failures**: Check refresh token validity
2. **Permission Errors**: Verify user has write access to workspace
