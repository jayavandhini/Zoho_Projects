

## Remote MCP Server with OAuth 2.1 Integration


```
├── mcp-server/                      # Remote MCP server with OAuth 2.1 integration
│   ├── mcpauthmiddleware.py         # Middleware for OAuth token validation and auth headers
│   ├── mcp_streamable_controller.py # MCP server setup and tool registration
│   └── server.py                    # Main server file with /.well-known/ endpoint and init function
│
├── oauth-2.1/                       # Standalone OAuth 2.1 authorization server
│   ├── auth_server.py               # Defines OAuth endpoints and server initialization
│   ├── views/                       # Login and consent pages
│   └── clients.db                   # SQLite database for clients and tokens
```

---

### Hosted Endpoints

* **MCP Server URL**
  `https://zoho-projects-2.onrender.com/date-time-server`

* **OAuth 2.1 Server URL**
  `https://oauth-server-drc6.onrender.com`

* **Complete documentation and implementation details** - remote-mcp-server-with-oauth-2.1-documentation

---

### Claude Integration

To integrate this MCP server with Claude, update your Claude configuration file as follows:

```json
{
  "mcpServers": {
    "date-time": {
      "command": "npx",
      "args": [
        "mcp-remote",
        "https://zoho-projects-2.onrender.com/date-time-server/"
      ]
    }
  }
}
```
---

## Langchain related files

Automated_bi.py – Latest version of the BI agent without reranker for fetching relevant tables.

Langchain_reranker.py – Latest version of the BI agent with RAG and reranker for fetching relevant tables.

embedtable.py – Standalone module for generating table embeddings (uses bge-m3).

mcp/ – Contains code related to MCP:

hybrid_automated.py – Integrates the Add Row MCP tool (from Zoho Analytics SDK) with the existing LangChain tools.

analytics.py – MCP server file for the above-mentioned Add Row MCP tool.

   
# LangChain Data Analytics Agent with RAG & Reranking

A sophisticated multi-agent system for natural language database querying, visualization, and analytics using LangChain, PostgreSQL, and advanced embedding techniques.

## Features

- **Natural Language to SQL**: Convert plain English questions to SQL queries
- **RAG-Enhanced Schema Discovery**: Uses embeddings and reranking to find relevant tables
- **Multi-Agent Architecture**: Specialized agents for different tasks (SQL generation, charting, insights)
- **Interactive Visualizations**: Automatic chart generation with Plotly
- **Result Caching**: Stores query results for efficient follow-up questions
- **Statistical Analysis**: Comprehensive EDA using ydata-profiling
- **Ambiguity Detection**: Smart question clarification system

## Prerequisites

- Python 3.8+
- PostgreSQL database
- OpenRouter API key (for Qwen model access)
- Required Python packages (see Installation)

## Installation

1. **Clone the repository**
```bash
git clone https://github.com/jayavandhini/Zoho_Projects
```

2. **Install dependencies**
```bash
pip install pandas plotly langchain psycopg2-binary ydata-profiling
pip install numpy sentence-transformers scikit-learn sqlite3
pip install FlagEmbedding
```

3. **Set up the database**
   - Ensure PostgreSQL is running
   - Create a database named `aiagent` (or modify connection parameters)
   - Prepare your schema embeddings database

4. **Configure API credentials**
   - Update the OpenRouter API key in the code
   - Modify database connection parameters if needed

## Architecture

### Core Components

1. **Main Agent**: Orchestrates the entire workflow and routes questions
2. **Schema Fetcher**: RAG-based table discovery and ambiguity checking  
3. **Dataframe Agent**: SQL generation and execution
4. **Chart Creation Agent**: Automated visualization generation
5. **Insights Agent**: Statistical analysis and follow-up question handling

### Key Technologies

- **LangChain**: Agent framework and prompt management
- **BGE-M3**: Embedding model for semantic table matching
- **BGE-Reranker-V2**: Advanced reranking for improved relevance
- **Qwen-2.5-72B**: Large language model via OpenRouter
- **PostgreSQL**: Primary database with dual schema support
- **SQLite + vec**: Embedding storage and similarity search

## Database Schema

The system works with two schemas:

- **`public`**: Your main operational data
- **`section1`**: Cached query results (auto-managed, max 5 tables)

##  Usage

### Basic Usage

```python
python langchain_reranker.py
```

The agent will:
1. Connect to PostgreSQL
2. Wait for your natural language questions
3. Route to appropriate workflow (CHART/INSIGHT)
4. Generate SQL, execute, and provide results

### Example Interactions

**Chart Generation:**
```
User: "Show me sales by region as a bar chart"
→ Generates SQL → Creates visualization → Displays chart
```

**Data Insights:**
```
User: "What are the top performing products this quarter?"
→ Analyzes data → Provides statistical insights → Answers follow-ups
```

**Follow-up Questions:**
```
User: "What's the average revenue per customer?"
→ Uses cached results when possible → Provides detailed analysis
```

##  Configuration

### Database Connection
```python
connect_postgres_tool(
    dbname="aiagent", 
    user="postgres", 
    password="your_password", 
    host="localhost", 
    port=5432
)
```

### Model Configuration
```python
llm = ChatOpenAI(
    model="qwen/qwen-2.5-72b-instruct",
    temperature=0,
    openai_api_key="your_openrouter_key",
    openai_api_base="https://openrouter.ai/api/v1"
)
```

### Embedding Settings
```python
embedding_model = SentenceTransformer(
    "BAAI/bge-m3", 
    trust_remote_code=True, 
    truncate_dim=384
)
reranker = FlagReranker('BAAI/bge-reranker-v2-m3', use_fp16=True)
```

## Tools & Functions

### Core Tools

| Tool | Purpose |
|------|---------|
| `schema_fetcher_tool` | Question preparation and schema discovery |
| `dataframe_agent_tool` | SQL generation and execution |
| `chart_creation_agent_tool` | Visualization creation |
| `insights_agent_tool` | Statistical analysis and insights |
| `connect_postgres_tool` | Database connection management |

### Utility Functions

- **RAG Search**: `get_relevant_tables_from_cache()` - Semantic table discovery
- **Ambiguity Check**: `check_ambiguity_tool()` - Question clarification
- **Result Storage**: `store_result_tables()` - Cache management
- **Statistical Analysis**: `statistical_insight_tool()` - EDA generation

## Workflow

```mermaid
graph TD
    A[User Question] --> B[Connect to DB]
    B --> C[Schema Fetcher Agent]
    C --> D{Question Type?}
    D -->|Chart| E[Dataframe Agent]
    D -->|Insight| E
    E --> F[Chart Agent]
    E --> G[Insights Agent]
    F --> H[Store Results]
    G --> H
    H --> I[Follow-up Questions]
    I --> J{Exit?}
    J -->|No| A
    J -->|Yes| K[End]
```

## Advanced Features

### RAG + Reranking
- Semantic table discovery using BGE-M3 embeddings
- Advanced reranking with BGE-Reranker-V2
- Top-50 retrieval → Top-10 reranking for precision

### Smart Caching
- Automatic result storage in `section1` schema
- LRU eviction (max 5 cached tables)
- Intelligent query routing to cached results

### Multi-Level SQL Processing
- Complex query decomposition
- Temporary table management
- Subquery dependency resolution

## Troubleshooting

### Common Issues

1. **Connection Errors**
   - Verify PostgreSQL is running
   - Check connection parameters
   - Ensure database exists

2. **Embedding Issues**
   - Verify `embeddings.db` exists
   - Check `vec0.dll` path
   - Rebuild embeddings if needed

3. **Model Errors**
   - Validate OpenRouter API key
   - Check model availability
   - Monitor rate limits

### Debug Mode
Enable verbose logging:
```python
agent = initialize_agent(
    tools=tools,
    llm=llm,
    agent=AgentType.STRUCTURED_CHAT_ZERO_SHOT_REACT_DESCRIPTION,
    verbose=True  # Enable this for debugging
)
```

## Limitations

- Requires pre-computed table embeddings
- Limited to PostgreSQL databases
- Depends on external API (OpenRouter)
- Maximum 5 cached result tables
- English language questions only
