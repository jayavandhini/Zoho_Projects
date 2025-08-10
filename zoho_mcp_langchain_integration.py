import os
import pandas as pd
from dotenv import load_dotenv
import plotly.express as px
from langchain.chat_models import ChatOpenAI
from langchain.agents import initialize_agent, AgentType
from langchain.prompts import PromptTemplate
from plotly.io import to_json
import json
from langchain.chains import LLMChain
from langchain.tools import tool
import psycopg2
from ydata_profiling import ProfileReport
import numpy as np
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity
import pickle
import sqlite3, json
from typing import List, Tuple
from FlagEmbedding import FlagReranker
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_openai import ChatOpenAI
from langchain.agents import initialize_agent, AgentType
import asyncio

load_dotenv()

global_conn = None

current_state = {
    "current_question_index": 0,
    "questions": [],
    "schema_summary": "",
    "clarification_attempts": 0,
    "current_df": None,
    "chart_meta": {},
    "temp_tables": {},
    "current_question": "",  
    "user_satisfied": False,
    "skip_asking": bool,
}

async def main():

    embedding_model = SentenceTransformer("BAAI/bge-m3", trust_remote_code=True, truncate_dim =384)
    reranker = FlagReranker('BAAI/bge-reranker-v2-m3', use_fp16=True)

    llm = ChatOpenAI(
        model="qwen/qwen-2.5-72b-instruct",
        temperature=0,
        openai_api_key=os.getenv("OPENAI_API_KEY"),
        openai_api_base="https://openrouter.ai/api/v1",
        request_timeout=30,  
        max_retries=2,       
    )

    def create_table_description(table_name, columns, schema_name="public"):
        """Create a descriptive text for a table that can be embedded."""
        column_descriptions = []
        for col in columns:
            if " (" in col and col.endswith(")"):
                col_name, col_type = col.split(" (", 1)
                col_type = col_type.rstrip(")")
                column_descriptions.append(f"{col_name} of type {col_type}")
            else:
                column_descriptions.append(col)
        
        description = f"Table {table_name} in {schema_name} schema contains columns: {', '.join(column_descriptions)}"
        return description

    def get_relevant_tables(
        question: str,
        top_k: int = 10,
        db_path: str = "embeddings.db",
        vec_ext_path: str = "./../vec0.dll",   
    ) -> List[Tuple[str, str, list, str]]:
        """
        Return up to `top_k` tables whose stored embeddings are closest to the
        question embedding, using sqlite-vec's cosine distance with reranking.
        """
        question_vec = embedding_model.encode(question)  
        vec_str = json.dumps(question_vec.tolist())      

        try:
            conn = sqlite3.connect(db_path)
            conn.enable_load_extension(True)
            try:                       
                conn.load_extension(vec_ext_path)
                print("connection successful")
            except sqlite3.OperationalError:
                pass                   

            sql = """
            SELECT  schema_name,
                    table_name,
                    columns,
                    description,
                    vec_distance_cosine(embedding, ?)  AS distance
            FROM    table_embeddings
            WHERE   embedding IS NOT NULL
            ORDER BY distance ASC
            LIMIT   50
            """

            rows = conn.execute(sql, (vec_str,)).fetchall()
            conn.close()

            if not rows:
                return []

            passages = [desc for _, _, _, desc, _ in rows]
            query_passage_pairs = [[question, passage] for passage in passages]
            
            rerank_scores = reranker.compute_score(query_passage_pairs)
            
            reranked_data = list(zip(rows, rerank_scores))
            reranked_data.sort(key=lambda x: x[1], reverse=True)
            
            relevant = []
            for idx, ((schema, table, cols, desc, _), score) in enumerate(reranked_data[:top_k], 1):
                try:
                    columns = json.loads(cols)
                except json.JSONDecodeError:
                    columns = eval(cols)
                relevant.append((schema, table, columns, desc))
                print(f"[RAG+Rerank] {idx}. {schema}.{table} (rerank_score={score:.4f})")

            return relevant

        except Exception as e:
            print(f"[RAG+Rerank] search failed → {e}")
            return []



    ambiguity_prompt = PromptTemplate.from_template("""
    You are an assistant checking whether a user's data-related question is ambiguous.

    User's question:
    "{question}"

    Schema summary (tables and columns from both public and section1 schemas):
    {schema_summary}

    IMPORTANT CONTEXT:
    - The PUBLIC SCHEMA contains the main operational data
    - The SECTION1 SCHEMA contains previously stored query results that may be relevant
    - The SECTION1 SCHEMA tables are named by their question use it to be accurate
    - Users may ask questions that can be answered using either schema
    - Users won't explicitly mention "previous results" but may ask questions that stored results can answer

    Rules for determining ambiguity:

    1. **Check Both Schemas**: Examine both public and section1 schemas for relevant data
    2. **Prioritize Efficiency**: If section1 has pre-computed results that answer the question, it's NOT ambiguous
    3. **Column Clarity**: 
    - If column names clearly exist in only one schema, it's clear
    - If columns exist in multiple tables but context makes the intent obvious, it's clear
    4. **Cross-Schema Analysis**: 
    - Consider if the question relates to stored results in section1
    - Check if question patterns match table names in section1 schema
    5. **Only mark as ambiguous if**:
    - Multiple schemas have similar data that could answer the question differently
    - Column combinations exist in multiple places with unclear intent
    - No clear path exists to determine which tables/columns to use

    DECISION PROCESS:
    - First check if section1 schema has relevant pre-computed data
    - Then check public schema for direct data access
    - Consider the most efficient and clear path to answer the question
    - Only ask for clarification if truly unable to determine the correct approach

    Respond **only** with:
    - "yes" → the question is ambiguous and clarification is needed
    - "no" → the question is clear enough to generate a query

    Do not include any explanations or additional text.
    """)
    ambiguity_chain = LLMChain(llm=llm, prompt=ambiguity_prompt)

    sql_prompt_template = """
    You are an expert SQL generator for a PostgreSQL database with the following schema:

    {schema_summary}

    User's question: {question}

    CRITICAL INSTRUCTIONS:
    1. ALWAYS check the SECTION1 SCHEMA first - it contains previously computed results that may directly answer the question
    2. If a table in section1 schema has data that answers the user's question, write a simple SELECT query from that table
    3. Only query the public schema if section1 doesn't have relevant data
    4. Table names in section1 schema often contain keywords from the questions they answer
    5. Prioritize efficiency - use existing results when possible

    DECISION PROCESS:
    - First: Scan section1 schema tables and their columns to see if any directly answer the question
    - Second: If section1 has partial relevant data, use it with minimal additional processing

    IF SECTION1 SCHEMA DOESNT HAVE ANY RELATABLE INFO FOR THE QUESTION:
    - DONT WORRY USE PUBLIC SCHEMA PEACEFULLY AND GENERATE APPROPRIATE SQL QUERY FOR THE QUESTION WITH PUBLIC SCHEMA

    SCHEMA PREFIX RULES:
    - For tables in section1 schema, ALWAYS use the prefix: section1.table_name
    - For tables in public schema, you can use just the table_name (no prefix needed)
    - NEVER omit the schema prefix for section1 tables

    **Step C: SQL Query Processing**
    Generate the SQL query for the given request. If the query contains nested subqueries:
    - Execute subqueries in dependency order
    - Store intermediate results in temporary tables
    - Run the main query against temporary tables
    - Proceed with final results to next steps

    Generate the most efficient SQL query - prefer section1 results over public schema queries.

    "Return only the SQL query as plain text. Do not include any markdown formatting, explanations, or additional text."
    """

    sql_prompt = PromptTemplate(input_variables=["question", "schema_summary"], template=sql_prompt_template)
    sql_chain = LLMChain(llm=llm, prompt=sql_prompt)

    chart_meta_prompt_template = """
    You are a data visualization assistant.
    Given the user's question:

    "{question}"

    Here are the columns in the resulting dataset:
    Columns: {columns}

    Your task is to suggest:
    1. A suitable chart type (e.g., bar, line, pie).
    2. Appropriate x-axis and y-axis column names from the list.

    IMPORTANT RULES:
    - DO NOT guess or invent column names.
    - Only use names that exist in the provided columns list.
    - Avoid using the same column for both x and y axes.
    - If there's only one column, treat it as the y-axis, and set the x-axis to a label or dummy category like "label".
    - If two columns are present, select the more categorical or identifier-like column for the x-axis and the numerical one for y-axis (if possible).

    Return your result strictly in valid JSON with keys:
    - chart_type
    - x_column
    - y_column
    - color_column (optional)

    Example:
    {{"chart_type":"bar", "x_column":"region", "y_column":"sales", "color_column":"category"}}
    """
    chart_meta_prompt = PromptTemplate(input_variables=["question", "columns"], template=chart_meta_prompt_template)
    chart_meta_chain = LLMChain(llm=llm, prompt=chart_meta_prompt)

    followup_prompt = PromptTemplate(
        input_variables=["question", "current_df"],
        template="""
    You are an assistant generating answer for user's question. 
    Follow the instructions:    
    Answer user question "{question}" in text based on the current dataframe data: 
    {current_df}

    If the current df doesn't have enough data for user's question return: "not enough data"
    """
    )

    followup_chain = LLMChain(llm=llm, prompt=followup_prompt)

    @tool
    def connect_postgres_tool(dbname: str ="aiagent", user: str ="postgres", password: str ="JaanuK@2004", host: str = "localhost", port: int = 5432) -> str:
        """Connect to PostgreSQL and return connection status."""
        try:
            conn = psycopg2.connect(dbname=dbname, user=user, password=password, host=host, port=port)
            print("[Tool] DB connected!")
            global global_conn
            global_conn = conn
            
            
            return "Database connected successfully"
        except Exception as e:
            print("[Tool] Failed to connect:", e)
            return f"Connection failed: {str(e)}"

    @tool
    def fetch_schema_summary_tool(question: str) -> str:
        """Fetch schema summary with RAG-based table filtering."""
        print("[Tool] fetch_schema_summary_tool called")
        try:
            current_state["current_question"] = question
            
            relevant_tables = get_relevant_tables(question, top_k=10)
            
            if not relevant_tables:
                print("[Tool] No relevant tables found")
                return "No relevant tables found in the database"
            
            summary_parts = []
            public_relevant = {}
            section1_relevant = {}
            
            for schema_name, table_name, columns, _ in relevant_tables:
                if schema_name == "public":
                    public_relevant[table_name] = columns
                else:
                    section1_relevant[table_name] = columns
            
            if public_relevant:
                summary_parts.append("=== PUBLIC SCHEMA (Relevant Tables) ===")
                for table, cols in public_relevant.items():
                    summary_parts.append(f"{table}: {', '.join(cols)}")
            
            if section1_relevant:
                summary_parts.append("\n=== SECTION1 SCHEMA (Relevant Stored Results) ===")
                for table, cols in section1_relevant.items():
                    summary_parts.append(f"{table}: {', '.join(cols)}")
            
            summary = "\n".join(summary_parts)
            current_state["schema_summary"] = summary
            
            print(f"[Tool] RAG-filtered schema retrieved with {len(relevant_tables)} relevant tables")
            return f"Relevant schema summary for question '{question}':\n{summary}"
                
        except Exception as e:
            print("[Tool] Failed to fetch schema:", e)
            return f"Failed to fetch schema: {str(e)}"
        
    @tool
    def store_temp_result_tool(sql_query: str, table_name: str = None) -> str:
        """Store SQL query result in temporary table for complex multi-level queries."""
        print("[Tool] store_temp_result_tool called")
        try:
            if not table_name:
                temp_count = len(current_state["temp_tables"])
                table_name = f"temp_result_{temp_count + 1}"
            
            df = pd.read_sql_query(sql_query, global_conn)
            print(f"[Tool] Query executed, storing {len(df)} rows in temp table: {table_name}")
            
            with global_conn.cursor() as cur:
                cur.execute(f"DROP TABLE IF EXISTS {table_name}")
                
                column_defs = []
                for col in df.columns:
                    dtype = str(df[col].dtype)
                    if 'int' in dtype:
                        sql_type = 'INTEGER'
                    elif 'float' in dtype:
                        sql_type = 'DECIMAL'
                    elif 'datetime' in dtype:
                        sql_type = 'TIMESTAMP'
                    elif 'bool' in dtype:
                        sql_type = 'BOOLEAN'
                    else:
                        sql_type = 'TEXT'
                    column_defs.append(f'"{col}" {sql_type}')
                
                create_sql = f"CREATE TEMP TABLE {table_name} ({', '.join(column_defs)})"
                cur.execute(create_sql)
                
                for _, row in df.iterrows():
                    placeholders = ', '.join(['%s'] * len(row))
                    insert_sql = f"INSERT INTO {table_name} VALUES ({placeholders})"
                    cur.execute(insert_sql, tuple(row))
                
                global_conn.commit()
            
            current_state["temp_tables"][table_name] = {
                "query": sql_query,
                "columns": df.columns.tolist(),
                "row_count": len(df)
            }
            
            return f"Temporary table '{table_name}' created with {len(df)} rows and columns: {df.columns.tolist()}"
        
        except Exception as e:
            print(f"[Tool] Error storing temp result: {e}")
            return f"Error storing temporary result: {str(e)}"

    @tool
    def generate_sql_tool(question: str) -> str:
        """Generate an SQL query from a natural language question."""
        print("[Tool] generate_sql_tool called")
        try:        
            schema_summary = current_state["schema_summary"]
            sql = sql_chain.run({"question": question, "schema_summary": schema_summary}).strip()
            sql = sql.lstrip("sql").strip().strip("```").strip()
            print("[Tool] Generated SQL:", sql)
            return f"Generated SQL query: {sql}"
        except Exception as e:
            print("[Tool] SQL generation error:", e)
            return f"Error generating SQL: {str(e)}"

    @tool
    def execute_sql_tool(sql: str) -> str:
        """Execute an SQL query and return the results summary."""
        print("[Tool] execute_sql_tool called")
        try:
            df = pd.read_sql_query(sql, global_conn)
            print(f"[Tool] SQL executed, rows fetched: {len(df)}")
            
            current_state["current_df"] = df
            
            result_summary = f"Query executed successfully. Retrieved {len(df)} rows with columns: {list(df.columns)}\n"
            if len(df) <= 10:
                result_summary += f"Sample data:\n{df.to_string()}"
            else:
                result_summary += f"First 5 rows:\n{df.head().to_string()}"
            
            return result_summary
        except Exception as e:
            print("[Tool] SQL execution error:", e)
            return f"SQL execution error: {str(e)}"

    @tool
    def generate_chart_meta_tool(question: str) -> str:
        """Generate chart type and axis metadata based on question and current dataframe."""
        print("[Tool] generate_chart_meta_tool called")
        try:
            df = current_state.get("current_df")
            if df is None:
                return "Error: No data available for chart generation"
            
            columns = df.columns.tolist()
            column_list_str = ", ".join(columns)
            response = chart_meta_chain.run(question=question, columns=column_list_str)
            
            response = response.strip()
            if response.startswith("```json"):
                response = response[7:]
            if response.endswith("```"):
                response = response[:-3]
            response = response.strip()
            
            meta = json.loads(response)
            
            if meta.get("x_column") and meta.get("x_column") not in columns:
                date_cols = [col for col in columns if 'date' in col.lower() or 'time' in col.lower()]
                meta["x_column"] = date_cols[0] if date_cols else columns[0]
                
            if meta.get("y_column") and meta.get("y_column") not in columns:
                numeric_cols = [col for col in columns if col != meta.get("x_column")]
                meta["y_column"] = numeric_cols[0] if numeric_cols else columns[-1]
            
            current_state["chart_meta"] = meta
            print("[Tool] Chart metadata generated:", meta)
            return f"Chart metadata generated: {json.dumps(meta, indent=2)}"
        except Exception as e:
            print("[Tool] Falling back to default chart meta due to:", e)
            df = current_state.get("current_df")
            columns = df.columns.tolist() if df is not None else []
                
            chart_type = "bar" 
            if "line" in question.lower() or "over time" in question.lower() or "trend" in question.lower():
                chart_type = "line"
            elif "pie" in question.lower():
                chart_type = "pie"
            
            date_cols = [col for col in columns if 'date' in col.lower() or 'time' in col.lower()]
            numeric_cols = [col for col in columns if col not in date_cols]
            
            if len(columns) == 1:
                meta = {"chart_type": chart_type, "x_column": None, "y_column": columns[0]}
            elif date_cols and numeric_cols:
                meta = {"chart_type": chart_type, "x_column": date_cols[0], "y_column": numeric_cols[0]}
            elif len(columns) >= 2:
                meta = {"chart_type": chart_type, "x_column": columns[0], "y_column": columns[1]}
            else:
                meta = {"chart_type": chart_type, "x_column": None, "y_column": columns[0] if columns else None}
            
            current_state["chart_meta"] = meta
            return f"Default chart metadata: {json.dumps(meta, indent=2)}"

    @tool
    def plot_chart_tool(question: str = "") -> str:
        """Plot a chart using the current dataframe and chart metadata."""
        print("[Tool] plot_chart_tool called")
        try:
            df = current_state.get("current_df")
            meta = current_state.get("chart_meta", {})
            
            if df is None:
                return "Error: No data available for plotting"
            
            chart_type = meta.get("chart_type", "bar")
            x = meta.get("x_column")
            y = meta.get("y_column")
            color = meta.get("color_column", None)

            if x is None or (x is not None and x not in df.columns):
                if df.shape[1] == 1:
                    y = df.columns[0]
                    df_plot = df.copy()
                    df_plot["index"] = range(len(df_plot))
                    x = "index"
                else:
                    date_cols = [col for col in df.columns if 'date' in col.lower() or 'time' in col.lower()]
                    if date_cols:
                        x = date_cols[0]
                        other_cols = [col for col in df.columns if col != x]
                        y = other_cols[0] if other_cols else df.columns[-1]
                    else:
                        x = df.columns[0]
                        y = df.columns[1] if len(df.columns) > 1 else df.columns[0]
                    df_plot = df
            else:
                df_plot = df

            if y is None or y not in df_plot.columns:
                numeric_cols = [col for col in df_plot.columns if col != x]
                y = numeric_cols[0] if numeric_cols else df_plot.columns[-1]

            print(f"[Tool] Plotting chart: type={chart_type}, x={x}, y={y}")
            
            if chart_type == "line":
                fig = px.line(df_plot, x=x, y=y, color=color, title=f"Line Chart: {question}")
            elif chart_type == "pie":
                fig = px.pie(df_plot, names=x, values=y, title=f"Pie Chart: {question}")
            else:
                fig = px.bar(df_plot, x=x, y=y, color=color, title=f"Bar Chart: {question}")

            fig.show(renderer="browser")
            return f"Chart displayed successfully. Type: {chart_type}, X-axis: {x}, Y-axis: {y}"
        except Exception as e:
            print("[Tool] Plotting error:", e)
            return f"Error plotting chart: {str(e)}"

    @tool
    def statistical_insight_tool() -> str:
        """
        Generates detailed EDA insights using ydata-profiling's computed statistics.
        """
        df = current_state.get("current_df")
        if df is None or df.empty:
            return "No data available for EDA insight generation."

        try:
            profile = ProfileReport(
                df, 
                title="EDA Report", 
                minimal=False,
                explorative=True
            )
            
            desc = profile.description_set
            insights = []
            
            if hasattr(desc, 'table'):
                table_stats = desc.table
                insights.append(f"Dataset Overview:")
                insights.append(f"  - Shape: {table_stats.get('n', 'N/A')} rows × {table_stats.get('p', 'N/A')} columns")
                insights.append(f"  - Memory usage: {table_stats.get('memory_size', 'N/A')} bytes")
                
                if 'n_cells_missing' in table_stats:
                    missing_cells = table_stats['n_cells_missing']
                    total_cells = table_stats.get('n_cells', 1)
                    missing_pct = (missing_cells / total_cells) * 100 if total_cells > 0 else 0
                    if missing_pct > 0:
                        insights.append(f"  - Missing data: {missing_cells} cells ({missing_pct:.1f}%)")

            if hasattr(desc, 'variables'):
                insights.append(f"\nVariable Statistics:")
                
                for var_name, var_info in desc.variables.items():
                    var_type = var_info.get('type', 'unknown')
                    insights.append(f"\n  {var_name} ({var_type}):")
                    
                    if var_type in ['Numeric', 'Integer', 'Float']:
                        if 'mean' in var_info:
                            insights.append(f"    - Mean: {var_info['mean']:.3f}")
                        if 'std' in var_info:
                            insights.append(f"    - Std Dev: {var_info['std']:.3f}")
                        if '50%' in var_info:
                            insights.append(f"    - Median: {var_info['50%']:.3f}")
                        elif 'median' in var_info:
                            insights.append(f"    - Median: {var_info['median']:.3f}")
                        
                        if 'min' in var_info and 'max' in var_info:
                            insights.append(f"    - Range: [{var_info['min']:.3f}, {var_info['max']:.3f}]")
                        
                        if 'skewness' in var_info:
                            skew_val = var_info['skewness']
                            if abs(skew_val) > 1:
                                skew_desc = "highly skewed" if abs(skew_val) > 2 else "moderately skewed"
                                direction = "right" if skew_val > 0 else "left"
                                insights.append(f"    - Distribution: {skew_desc} {direction} (skew: {skew_val:.3f})")
                    
                    elif var_type in ['Categorical', 'Text', 'String']:
                        if 'distinct_count' in var_info:
                            insights.append(f"    - Unique values: {var_info['distinct_count']}")
                        elif 'unique' in var_info:
                            insights.append(f"    - Unique values: {var_info['unique']}")
                        
                        if 'mode' in var_info:
                            mode_val = var_info['mode']
                            insights.append(f"    - Most frequent: '{mode_val}'")
                    
                    if 'n_missing' in var_info:
                        missing_count = var_info['n_missing']
                        if missing_count > 0:
                            missing_pct = (missing_count / len(df)) * 100
                            insights.append(f"    - Missing: {missing_count} ({missing_pct:.1f}%)")

            if hasattr(desc, 'alerts') and desc.alerts:
                insights.append(f"\nCorrelation:")
                for alert in desc.alerts:
                    insights.append(f"    - {str(alert)}")

            try:
                profile.to_file("eda_report.html")
                insights.append(f"\nDetailed EDA report saved as 'eda_report.html'")
            except Exception as e:
                insights.append(f"\nNote: Could not save HTML report: {str(e)}")

            return "\n".join(insights)

        except Exception as e:
            insights = [f"Using fallback pandas analysis (ydata-profiling error: {str(e)})"]
            insights.append(f"\nDataset Overview:")
            insights.append(f"  - Shape: {df.shape}")
            insights.append(f"  - Memory usage: {df.memory_usage(deep=True).sum()} bytes")
            
            numeric_cols = df.select_dtypes(include=['number']).columns
            if len(numeric_cols) > 0:
                insights.append(f"\nNumerical Variables:")
                desc_stats = df[numeric_cols].describe()
                
                for col in numeric_cols:
                    insights.append(f"\n  {col}:")
                    insights.append(f"    - Mean: {desc_stats.loc['mean', col]:.3f}")
                    insights.append(f"    - Median: {desc_stats.loc['50%', col]:.3f}")
                    insights.append(f"    - Std Dev: {desc_stats.loc['std', col]:.3f}")
                    
                    missing = df[col].isnull().sum()
                    if missing > 0:
                        insights.append(f"    - Missing: {missing} ({missing/len(df)*100:.1f}%)")
            
            categorical_cols = df.select_dtypes(include=['object', 'category']).columns
            if len(categorical_cols) > 0:
                insights.append(f"\nCategorical Variables:")
                for col in categorical_cols:
                    unique_count = df[col].nunique()
                    insights.append(f"\n  {col}: {unique_count} unique values")
                    
                    missing = df[col].isnull().sum()
                    if missing > 0:
                        insights.append(f"    - Missing: {missing} ({missing/len(df)*100:.1f}%)")
            

            
            return "\n".join(insights)
        
    @tool
    def followup_answer(question: str = "") -> str:
        """
        Handles both initial text insights and follow-up questions using current dataframe.
        """
        try:
            import pandas as pd

            df_raw = current_state.get("current_df")
            current_question = current_state.get("current_question", "")

            if df_raw is None:
                return f"FOLLOWUP_QUESTION: {question or current_question}"

            if isinstance(df_raw, pd.DataFrame):
                df = df_raw
            else:
                df = pd.DataFrame(df_raw)

            if df.empty:
                return f"FOLLOWUP_QUESTION: {question or current_question}"

            df_preview = (
                df.fillna("")
                .applymap(str)
                .to_dict(orient="records")
            )
            df_json = json.dumps(df_preview, indent=2)

            if not question.strip():
                question = current_question or "Provide insights from the current data"

            response = followup_chain.run({
                "question": question,
                "current_df": df_json
            })

            if "not enough data" in response.lower():
                current_state["last_followup_question"] = question
                return f"FOLLOWUP_QUESTION: {question}"
            
            return response.strip() or f"FOLLOWUP_QUESTION: {question}"

        except Exception as e:
            return f"Error generating insights or handling follow-up: {str(e)}"

    @tool
    def check_ambiguity_tool(question : str) -> str:
        """Check if the user's question is ambiguous given the database schema."""
        print("[Tool] check_ambiguity_tool called")
        try:
            current_state["current_question"]=question
            schema_summary = current_state["schema_summary"]
            answer = ambiguity_chain.run({"question": question, "schema_summary": schema_summary}).strip().lower()
            print("[Tool] Ambiguity response:", answer)
            
            if answer == "yes":
                return f"AMBIGUOUS: The question '{question}' is ambiguous and needs clarification."
            else:
                return f"CLEAR: The question '{question}' is clear and can be processed."
        except Exception as e:
            print("[Tool] Ambiguity check error:", e)
            return f"Error checking ambiguity: {str(e)}"

    @tool
    def user_interaction_tool(ask_user: str) -> str:
        """Ask user for Question/Clarification/Satisfaction/Doubts"""
        print("[Tool] user_interaction_tool called")
        user_answer = input(ask_user)
        current_state["last_followup_question"] = user_answer.strip()
        return user_answer
    
    @tool
    def check_exit_tool(user_input: str) -> str:
        """Check if user wants to exit by looking for exit keywords."""
        exit_words = ['exit', 'quit', 'bye', 'goodbye', 'stop']
        if any(word in user_input.lower().strip() for word in exit_words):
            return "EXIT_DETECTED"
        return "CONTINUE"

    @tool
    def store_result_tables() -> str:
        """Store the dataframe and question of the current question in database if the user is satisfied with the output."""
        print("[Tool] Store_result_tables called")
        
        try:
            df = current_state.get("current_df")
            current_question = current_state.get("current_question", "") 
            
            if df is None:
                return "Error: No data available to store"
            
            if not current_question:
                return "Error: No current question to associate with the data"

            with global_conn.cursor() as cur:
                cur.execute("CREATE SCHEMA IF NOT EXISTS section1;")
                
                cur.execute("""
                    SELECT table_name FROM information_schema.tables 
                    WHERE table_schema = 'section1' ORDER BY table_name;
                """)
                existing_tables = cur.fetchall()
                table_count = len(existing_tables)

                if table_count >= 5:
                    oldest_table = existing_tables[0][0]
                    cur.execute(f"DROP TABLE IF EXISTS section1.{oldest_table};")
                    
                    embed_conn = sqlite3.connect('embeddings.db')
                    embed_cursor = embed_conn.cursor()
                    embed_cursor.execute('''
                        DELETE FROM table_embeddings 
                        WHERE schema_name = ? AND table_name = ?
                    ''', ("section1", oldest_table))
                    embed_conn.commit()
                    embed_conn.close()
                    
                    table_count -= 1

                question_clean = current_question.lower()
                question_clean = ''.join(c if c.isalnum() or c.isspace() else '' for c in question_clean)
                question_clean = '_'.join(question_clean.split())
                table_name = f"q{table_count + 1}_{question_clean}"

                column_definitions = []
                clean_columns = []
                for col in df.columns:
                    dtype = str(df[col].dtype)
                    if 'int' in dtype:
                        sql_type = 'INTEGER'
                    elif 'float' in dtype:
                        sql_type = 'DECIMAL'
                    elif 'datetime' in dtype or 'timestamp' in dtype:
                        sql_type = 'TIMESTAMP'
                    elif 'bool' in dtype:
                        sql_type = 'BOOLEAN'
                    else:
                        sql_type = 'TEXT'
                    
                    clean_col = col.replace(' ', '_').replace('-', '_').replace('.', '_')
                    clean_col = ''.join(c for c in clean_col if c.isalnum() or c == '_')
                    column_definitions.append(f'"{clean_col}" {sql_type}')
                    clean_columns.append(f'"{clean_col}"')

                create_table_sql = f"""
                    CREATE TABLE section1."{table_name}" (
                        id SERIAL PRIMARY KEY,
                        {', '.join(column_definitions)},
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    );
                """
                cur.execute(create_table_sql)

                for _, row in df.iterrows():
                    values = []
                    for val in row:
                        if pd.isna(val):
                            values.append('NULL')
                        elif isinstance(val, str):
                            escaped_val = val.replace("'", "''")
                            values.append(f"'{escaped_val}'")
                        else:
                            values.append(str(val))
                    
                    insert_sql = f"""
                        INSERT INTO section1."{table_name}" ({', '.join(clean_columns)})
                        VALUES ({', '.join(values)});
                    """
                    cur.execute(insert_sql)

                global_conn.commit()

                new_table_description = create_table_description(table_name, clean_columns, "section1")
                new_embedding = embedding_model.encode([new_table_description])[0]
                
                embed_conn = sqlite3.connect('embeddings.db')
                embed_cursor = embed_conn.cursor()
                embed_cursor.execute('''
                    INSERT OR REPLACE INTO table_embeddings 
                    (schema_name, table_name, columns, description, embedding)
                    VALUES (?, ?, ?, ?, ?)
                ''', ("section1", table_name, str(clean_columns), new_table_description, pickle.dumps(new_embedding)))
                embed_conn.commit()
                embed_conn.close()
            
            return f"Successfully stored results in section1.{table_name} with {len(df)} rows"
            
        except Exception as e:
            print(f"[Tool] Error storing results: {e}")            
            try:
                global_conn.rollback()
            except:
                pass
            return f"Error storing results: {str(e)}"
    @tool
    def promote_question_tool(_: str = "") -> str:
        """
        Promotes the last follow-up question into a new main question.
        This tool should be triggered when the user asks new questions on the previous question".
        """
        followup = current_state.get("last_followup_question", "").strip()
        original = current_state.get("current_question", "").strip()

        if not followup:
            return "Sorry, no follow-up question detected to promote as new."

        combined = f"{original}, {followup}"
        current_state["current_question"] = combined

        return f"NEW_QUESTION_PROMOTED: {combined}"

    @tool
    def schema_fetcher_tool(question: str) -> str:
        """Prepares the system by getting user question and checking ambiguity and fetching schema summary"""
        if question.strip():
            question = question.strip()
            current_state["current_question"] = question
            
        else:
            print("[schema_fetcher_tool] No question provided — LLM should ask using user_interaction_tool")

        prep_prompt = PromptTemplate(
        input_variables=["question"],
        template="""
        You are an assistant preparing the system for question answering.

        Your current context is:
        Current question: {question}

        Instructions:
        1. If the current question is not empty, skip asking and proceed to fetch schema using it.
        2. If the current question is empty, ask the user to provide one using the tool.
        3. First Check if the question is ambiguous. If yes, ask for clarification,
        4. After getting no for ambiguous check, fetch schema summary.
        5. Exit.
        **When using action: Final Answer, return only plain text. Do NOT include code blocks (```), markdown tables, or formatting.**
        """
        )
        final_prompt = prep_prompt.format(question=question)
        prep_tools = [
            check_ambiguity_tool,
            fetch_schema_summary_tool,
            user_interaction_tool,
        ]

        prep_agent = initialize_agent(
            tools=prep_tools,
            llm=llm,
            agent=AgentType.STRUCTURED_CHAT_ZERO_SHOT_REACT_DESCRIPTION,
            verbose=True,
            max_iterations=100,
            handle_parsing_errors=True,
        )

        print("[schema_fetcher_tool] STARTING...")
        prep_result = prep_agent.run(final_prompt)
        print("[schema_fetcher_tool] FINISHED.")

        return prep_result

    @tool
    def dataframe_agent_tool(question: str) -> str:
        """Generates SQL query and executes it to create dataframe for the user question"""
        current_state["current_question"] = question
        
        dataframe_prompt = PromptTemplate.from_template(f"""
        You are an assistant generating sql query for the user question '{question}' and executing it to create a dataframe.        
        Follow the given instructions:
        1. SQL Query Processing
        * Generate the SQL query for the given request.
        * if the question is repeated the generated sql would use the previous result table for querying and its completely fine.
        * RIGHT AFTER THE SQL GENERATION U HAVE TO CHECK FOR SUBQUERIES TO DECIDE YOUR WORKFLOW WHETHER TO USE TEMP TABLE STORAGE OR NOT, If the query contains nested subqueries:
        * Execute subqueries in dependency order
        * Store intermediate results in temporary tables using store_temp_result_tool
        * Run the main query against temporary tables
        * Proceed with final results to next steps
        IMPORTANT RULES:
                * IF YOU FEEL THAT THE GENERATED QUERY IS INCOMPLETE TRY EXECUTING IT ONCE AND DECIDE.
                * IF YOU FEEL THAT THE GENERATED QUERY POINTS TO THE TABLE WHICH MIGHT NOT EXIST, FETCH THE SCHEMA SUMMARY AGAIN AND YOU CHECKTHROUGH IT AND MAKE SURE THAT IT DOESNT EXIST NOT ONLY IN PUBLIC SCHEMA BUT ALSO IN SECTION1 SCHEMA.
                * IF IT DIRECTLY FETCHES FROM A TABLE DIRECTLY DONT INTERFERE WITH THE QUERY, IT COULD BE A REPEATED QUESTION
                * if the question is repeated the generated sql would use the previous result table for querying and its completely fine.
                *IF THE QUERY HAS MULTIPLE SUBQUERIES OR CORRELATED SUBQUERIES U MUST USE TEMP TABLE PROCEDURE.
                *IF THE QUERY DOESNOT NEED THE TEMP TABLE (HAS ONLY ONE SUBQUERY OR EASILY EXECUTABLE IN ONE GO) DONT USE TEMP TABLE PROCEDURE.
                *YOU HAVE TO THINK ON YOUR OWN TO DECIDE WHETHER U HAVE TO USE TEMP TABLES OR NOT. 
        2. Execute the query to create dataframe
        If you have any (doubt/errors/suggestion/repeated failures) ask the user and clarify.""" )

        dataframe_tools = [
            generate_sql_tool,
            store_temp_result_tool,
            execute_sql_tool,
            user_interaction_tool,
        ]

        dataframe_agent = initialize_agent(
            tools=dataframe_tools,
            llm=llm,
            agent=AgentType.STRUCTURED_CHAT_ZERO_SHOT_REACT_DESCRIPTION,
            verbose=True,
            max_iterations=100,
            handle_parsing_errors=True,
        )
        print("[dataframe_agent_tool] STARTING...")
        dataframe_result = dataframe_agent.run(dataframe_prompt)
        print("[dataframe_agent_tool] FINISHED.")

        return dataframe_result

    @tool
    def chart_creation_agent_tool(question: str) -> str:
        """Creates chart from existing dataframe for the user question"""
        
        chart_prompt = PromptTemplate.from_template(f"""
        You are an assistant that creates charts from existing dataframe for the user question '{question}'.        
        Follow the given instructions:
        1. Generate chart metadata for the current dataframe
        2. Plot the chart
        3. Ask if user is satisfied with the chart. If not satisfied, ask for improvements and think how to implement the improvements and then execute.
        If you have any (doubt/errors/suggestion/repeated failures) ask the user and clarify.""" )

        chart_tools = [
            generate_chart_meta_tool,
            plot_chart_tool,
            user_interaction_tool,
        ]

        chart_agent = initialize_agent(
            tools=chart_tools,
            llm=llm,
            agent=AgentType.STRUCTURED_CHAT_ZERO_SHOT_REACT_DESCRIPTION,
            verbose=True,
            max_iterations=100,
            handle_parsing_errors=True,
        )
        print("[chart_creation_agent_tool] STARTING...")
        chart_result = chart_agent.run(chart_prompt)
        print("[chart_creation_agent_tool] FINISHED.")

        return chart_result

    @tool
    def insights_agent_tool(question: str) -> str:
        """Generates text answer and insights for current dataframe and handles follow-up questions."""
        current_question = current_state.get("current_question", "")
        df_preview = current_state.get("current_df")
        if df_preview is None or df_preview.empty:
            return "Error: No data found. Please generate chart first before requesting insights."

        df_preview_json = json.dumps(
        df_preview.head(10).fillna("null").astype(str).to_dict(orient="records"),
        indent=2
        )

        insights_prompt = f"""You are an assistant that provides user statistical and textual insights and answer their follow up questions.
        1. Generate statistical summary insights.
        2. Then, answer this main question from the user using the current data:
        "{current_question}"
        Data preview:
        {df_preview_json}
        3. Ask the user if they have follow-up questions. If they ask one follow these rules:

        
        STRICT RULES

        • You may use ONLY the current dataframe. Do NOT hallucinate or assume unseen data.  
        • Acceptable follow-ups: statistical or textual questions that the current dataframe can fully answer.

        UNACCEPTABLE follow-ups (MUST RETURN FOLLOWUP_QUESTION: [follow-up]):
        -Requests for charts or visualisations  
        -General or conceptual questions not grounded in the dataframe / BI context  
        -Any question that cannot be completely answered with the current dataframe  

        If the follow-up is UNACCEPTABLE **or** the dataframe is insufficient, you MUST reply with **exactly**: FOLLOWUP_QUESTION: [follow-up]

        If the tool `followup_answer` already delivered `FOLLOWUP_QUESTION: [follow-up]`, you must mention only `FOLLOWUP_QUESTION: [follow-up]` in your final answer and then exit.

        Additional constraints:
        • No markdown, code blocks, or tables — plain text only.  
        • No partial, vague, or speculative answers.  
        • Never bypass these rules.
        """

        insights_tools = [
            statistical_insight_tool,
            followup_answer,
            user_interaction_tool,
        ]

        insights_agent = initialize_agent(
            tools=insights_tools,
            llm=llm,
            agent=AgentType.STRUCTURED_CHAT_ZERO_SHOT_REACT_DESCRIPTION,
            verbose=True,
            max_iterations=100,
            handle_parsing_errors=True,
        )

        try:
            print("[insights_agent_tool] STARTING...")
            response = insights_agent.run(insights_prompt)
            print("[insights_agent_tool] FINISHED.")
            return response
        except Exception as e:
            return f"Error generating insights or handling follow-up: {str(e)}"
        
    config = {
             "ZohoanalyticsMCP": {
                "command": "docker",
                "args": ["run",
                "-e", "ANALYTICS_CLIENT_ID=1000.H0AKO9LV0M8LU9KOPO4MRYHNIQSNND",
                "-e", "ANALYTICS_CLIENT_SECRET=8749535c1a16137ff3710a19cf4661efb708dd93f3",
                "-e", "ANALYTICS_REFRESH_TOKEN=1000.793c8fcc2863c8da2009ecd58a411baf.cb87e824960bb6564f30e16ca5466ef5",
                "-e", "ANALYTICS_ORG_ID=60041036516",
                "-e", "ANALYTICS_DC_LOCATION=IN",
                "-e", "ANALYTICS_ACCOUNTS_SERVER_URL=https://accounts.zoho.in",
                "-e", "ANALYTICS_ANALYTICS_SERVER_URL=https://analyticsapi.zoho.in",
                "-i",
                "--rm",
                "-v", "C:/Users/Jayavandhini/mcp_data:/app/mcp_data",
                "zoho-analytics-default"],
                "transport": "stdio",       
            }
            }

    
    client = MultiServerMCPClient(config)
    tools = await client.get_tools()
    print("Available tools:", tools)


    lang_tools = [
        connect_postgres_tool,
        user_interaction_tool, 
        schema_fetcher_tool,
        dataframe_agent_tool, 
        store_result_tables,     
        chart_creation_agent_tool,   
        insights_agent_tool,
        promote_question_tool,
        check_exit_tool,
    ]
    lang_tools.extend(tools)  

    main_agent = initialize_agent(
        tools=lang_tools,
        llm=llm,
        agent=AgentType.STRUCTURED_CHAT_ZERO_SHOT_REACT_DESCRIPTION,
        verbose=True,
        max_iterations=100,
        handle_parsing_errors=True,
    )

    response = await main_agent.ainvoke({"input": """
    You are the MAIN AGENT responsible for routing the user's question to the correct workflow.
    **INITIAL SETUP**
        -Connect to the DB.
                            
    Classify the question into one of the following:
    1. CHART → If user asks for show/visualization/chart/plot.
    2. INSIGHT → If user wants data-based answer but doesn’t mention chart.
    3. CHAT → If it’s a general or conceptual question, do not answer and ask for bi related question.
    4. ADD ROW REQUEST → Add row and check if exit is detected.
                                         
    Continue asking for new question until you detect exit word in user's input.
    
    ****
                            
    **INSTRUCTIONS**
        -Never answer to general questions. Strictly adhere only to the schema provided and answer only to analytical questions.
        
                            
    """})
    print(response)
    print("Agent initialized successfully!")
    
    

asyncio.run(main())
    

