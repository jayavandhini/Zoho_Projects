# Zoho Analytics Metadata Tools API Documentation

## Overview

The **Zoho Analytics Metadata Tools API** is a **FastAPI application** that provides an advanced AI-powered assistant for interacting with Zoho Analytics data.
Built using **Langchain** and deployed with **Langserve**, this API offers:

* Natural language querying capabilities
* Workspace management
* Intelligent view discovery

---

## Architecture

### Core Components

* **FastAPI Application** – REST API framework providing the web interface
* **Langchain Agent** – AI-powered agent using OpenAI tools for intelligent task execution
* **Langserve** – Deployment framework for serving the Langchain agent
* **Zoho Analytics Client** – Integration layer for Zoho Analytics API
* **Gemini 2.5 Flash** – Large Language Model powering intelligent responses

### Agent Architecture

The system uses a **proactive data assistant approach** that:

1. Uses workspace and view tools to understand the data landscape
2. Queries data as needed to provide complete answers
3. Combines information from multiple tools for comprehensive responses

---

## Configuration

### Environment Variables

#### Required

```bash
OPENAI_API_KEY=your_openai_api_key_here
```

#### Optional Query Configuration

```bash
QUERY_DATA_RESULT_ROW_LIMITS=20      # Default: 20 rows
QUERY_DATA_POLLING_INTERVAL=4        # Default: 4 seconds
QUERY_DATA_QUEUE_TIMEOUT=120         # Default: 120 seconds
QUERY_DATA_QUERY_EXECUTION_TIMEOUT=30 # Default: 30 seconds
```

#### Optional LangSmith Configuration

```bash
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=your_langsmith_api_key_here
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
LANGSMITH_PROJECT=your_project_name
```

#### Zoho Analytics Configuration

The application uses hardcoded Zoho Analytics credentials:

```bash
CLIENTID=xxxx
CLIENTSECRET=xxxx
REFRESHTOKEN=xxxx
ORGID=xxxx
```

---

## API Endpoints

### Main Chat Endpoint

**POST** `/invoke`
The primary endpoint for interacting with the AI assistant.

**Request Format:**

```json
{
  "input": {
    "chat_history": [
      { "type": "human", "content": "Previous user message" },
      { "type": "ai", "content": "Previous AI response" }
    ],
    "input": "Your current question or request"
  }
}
```

**Response Format:**

```json
{
  "output": "AI assistant response with data insights and analysis"
}
```

### Additional Langserve Endpoints

* **GET** `/playground` – Interactive playground interface
* **POST** `/stream` – Streaming responses
* **POST** `/batch` – Batch processing

---

## Available Tools

### Workspace Management

* **`get_workspaces()`**

  * Fetches all accessible workspaces in the organization
  * Returns list of workspace details (IDs, names)

* **`get_views(workspace_id)`**

  * Returns all views for a specific workspace
  * Input: `workspace_id` (string)
  * Output: Complete list of views with metadata

### Intelligent View Discovery

* **`search_view_list(workspace_id, natural_language_query, view_contains_str, allowedViewTypesIds)`**

  * Advanced view search using RAG (Retrieval-Augmented Generation)
  * Parameters:

    * `workspace_id` (string, required)
    * `natural_language_query` (string, optional)
    * `view_contains_str` (string, optional)
    * `allowedViewTypesIds` (list\[int], optional)
  * Supported View Types:

    * `0`: Table
    * `2`: Chart
    * `3`: Pivot Table
    * `4`: Summary View
    * `6`: Query Table
    * `7`: Dashboard
  * Returns: Ranked list of relevant views

* **`get_view_details(view_id)`**

  * Retrieves details of a specific view
  * Input: `view_id` (string)
  * Output: View structure, columns, data types, and properties

### Data Querying

* **`query_data(workspace_id, sql_query)`**

  * Executes SQL queries against Zoho Analytics data
  * Features:

    * Returns top 20 rows by default
    * Handles special characters in names
    * Optimized for performance with timeouts
    * Supports joins, unions, subqueries (max 1 nesting)
  * Returns: CSV-formatted results with headers

### Utility Tools

* **`add_tool(a, b)`** – Simple integer addition (example/testing)
* **`greets()`** – Example testing tool

---

## Query Execution Process

### SQL Query Workflow

1. **Query Submission** – SQL query sent to Zoho Analytics
2. **Job Initiation** – Bulk export job created
3. **Polling System** – Monitors job status
4. **Status Handling**:

   * `1001`: Job not initiated
   * `1002`: Job in progress
   * `1003`: Error occurred
   * `1004`: Job completed successfully
5. **Data Retrieval** – CSV results downloaded and processed
6. **Response** – Returns formatted data

### Timeout Management

* Queue Timeout: 120 seconds
* Execution Timeout: 30 seconds
* Polling Interval: 4 seconds

---

## Intelligent Search Algorithm

The `search_view_list` tool applies a **multi-epoch filtering system**:

1. **Initial Filtering** – Views matching basic criteria
2. **Batch Processing** – Processes in batches of 15
3. **LLM Ranking** – Each batch ranked using Gemini 2.5 Flash
4. **Iterative Refinement** – Narrows down results across epochs
5. **Final Selection** – Returns top-ranked relevant views

---

## Usage Examples

### Basic Data Query

```json
{
  "input": {
    "input": "Show me the top 10 customers by revenue from the sales workspace"
  }
}
```

The assistant will:

1. Identify the sales workspace
2. Find relevant revenue/customer tables
3. Execute an SQL query
4. Return formatted results with analysis

---

## Development and Deployment

### Local Development

```bash
# Install dependencies
pip install -r requirements.txt

# Set environment variables
export OPENAI_API_KEY=your_key_here

# Run the application
python server.py
```

The server starts at:
`http://localhost:8000`

---

## Monitoring and Observability

### LangSmith Integration

* **Trace Visualization** – Execution traces with tool calls
* **Performance Metrics** – Response times, token usage, success rates
* **Error Analysis** – Detailed traces with debugging context

---

## Support and Troubleshooting

### Common Issues

**Query Timeout**

* Simplify complex queries
* Reduce data volume
* Check network connectivity

**Authentication Failures**

* Verify Zoho Analytics credentials
* Check refresh token expiration
* Validate organization ID
